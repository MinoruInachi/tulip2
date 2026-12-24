/* ESP32-P4 platform glue for modsurfer: EK79007 1024×600 DSI panel,
 * GT911 touch, USB-host keyboard, PSRAM asset prep. Deliberately built
 * on core-IDF APIs only (no BSP / managed components) so it drops into
 * the MicroPython esp32 port's build; the wiring constants come from the
 * ESP32-P4-Function-EV-Board BSP sources. */
#include <stdlib.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"

#include <math.h>

#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/i2c_master.h"
#include "esp_cache.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_lcd_mipi_dsi.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_ldo_regulator.h"
#include "esp_log.h"
#include "esp_timer.h"

#include "py/obj.h"
#include "py/runtime.h"

#include "surfer_port.h"
#include "hal_p4.h"
#include "usb_input.h"
#include "i2c_shell.h"   /* shell_i2c_ping: any bus, see i2c_shell.c */
#include "usb_gadget.h"
#include "qwstpad.h"
#include "minijoy.h"
#include "tab5.h"
#include "tab5_kbd.h"


#define TAG "surfer_p4"

static const surf_hal *p4_hal;

/* ESP32-P4[X]-Function-EV-Board wiring (from the BSP).
 *
 * Backlight and panel reset are NOT on their stock pins: GPIO 26/27 are
 * the Full-Speed OTG PHY (D-/D+), which is the port we run USB host on
 * so that a hub can enumerate at FS with no Transaction Translator —
 * IDF's external-hub driver still has no TT layer as of 6.0, so a FS
 * keyboard behind an HS hub is impossible. So the panel's two signals
 * move to 4/5, which on both EV boards is a pair of dupont jumpers from
 * the header to the display header, not a solder mod.
 *
 * Both boards are wired the same way. If a future board's stock pins
 * differ, override here — this is the only place they are named. */
/* ---- WHICH PANEL ----------------------------------------------------
 *
 * Two panels, one connector, and they disagree about almost everything
 * except the DSI lanes: the EK79007 wants vendor registers and two GPIOs
 * (backlight and reset), the OTA7290B wants neither and is brought up
 * entirely over the I2C the touch controller already uses.
 *
 * Pick one with PANEL= and reflash to swap. The board's DSI connector is a
 * pin-for-pin copy of the Raspberry Pi 4B 15-pin DSI, so the Waveshare
 * panel plugs in with a stock 22-to-15-pin FPC cable — the only wiring
 * that is ours is 5V/GND to the panel's own power header, which needs
 * >=0.43A and should NOT come off a USB-powered board's 5V rail. */
#define TULIP_NORMAL     0     /* the EV board's own 7", 1024x600  (EK79007) */
#define TULIP_WIDE       1     /* Waveshare 8.8-DSI-TOUCH-A, 480x1920 (OTA7290B) */

/* WHICH ONE IS A BUILD ARGUMENT: `make esp32-p4 PANEL=normal`, which
 * writes build/gen/tulip_panel.h. A generated HEADER rather than a -D
 * because a compile definition threaded through cmake is read at
 * CONFIGURE time and cached, so changing it would relink the previous
 * panel's binary in silence -- and this is the one define in the tree
 * where being wrong is a MEMORY bug rather than a layout one (see
 * tools/gen_panel.py). __has_include so the file still compiles in an
 * IDE, or any build that never ran the generator, falling back to the
 * default below. */
#if defined(__has_include)
#if __has_include("tulip_panel.h")
#include "tulip_panel.h"
#endif
#endif

#ifndef TULIP_PANEL
#define TULIP_PANEL      TULIP_WIDE
#endif

/* The Elecrow board (board.h) has a 9.0" 1024x600 on its own FPC and no
 * second connector, so the wide panel cannot be on it. Refused rather
 * than quietly building a 480-wide stride into a 1024-wide raster. */
#if TULIP_BOARD_ELECROW_V1 && TULIP_PANEL != TULIP_NORMAL
#error "ELECROW_V1 has the 9.0\" 1024x600 panel: build it with PANEL=normal"
#endif

#define PIN_I2C_SDA      7     /* DSI FFC pin 12 (Pi's SDA0) */
#define PIN_I2C_SCL      8     /* DSI FFC pin 11 (Pi's SCL0) */
#define DSI_LANES        2
#define DSI_LDO_CHAN     3     /* LDO_VO3 feeds VDD_MIPI_DPHY */
#define DSI_LDO_MV       2500
#define GT911_ADDR       0x5D
#define GT911_ADDR_ALT   0x14  /* ...and where the 8.8"'s GT9271 answers */

#if TULIP_BOARD_TAB5

/* M5STACK TAB5: a 5" 720x1280 panel scanned PORTRAIT, run landscape the
 * way the 8.8" is, by the hal turning each dirty rect on its way out.
 * Three panels have shipped behind the same connector, told apart by
 * what answers on I2C once the reset lines are released (tab5_detect):
 *
 *   v1   ILI9881C + GT911 touch at 0x14           -- brought up 2026-12-19
 *   v2   ST7123, display and touch on one die, 0x55, touch fw != 1
 *                                                 -- NOT brought up here
 *   v2   ST7121, same shape, touch fw == 1 (units built from 2026-04-28)
 *
 * The ST7121 is what this port was brought up on, with M5Stack's own
 * numbers for it (their BSP, via tulipcc's Tab5 port): 965 Mbps lanes
 * and 70 MHz, 802 x 1524 total = 57.3 Hz. These defines are its; the
 * v1's are tab5_v1_timing below, chosen at run time because which panel
 * this is is only known once it answers on I2C. The ST7123 prints what
 * it is and gets the ST7121's table, which leaves it lit and blank --
 * its init table is a vendor blob, and nothing here could check it. */
#define LCD_W            720
#define LCD_H            1280
#define DSI_LANE_MBPS    965
#define DPI_CLK_MHZ      70
#define TIM_HPW          2
#define TIM_HBP          40
#define TIM_HFP          40
#define TIM_VPW          20
#define TIM_VBP          24
#define TIM_VFP          200
#define PIN_BACKLIGHT    BOARD_LCD_BL_PWM
/* The touch controller reports in the panel's own portrait frame, so
 * the rotation below is all the mapping it needs. */
#define TOUCH_FLIP       0
/* 90: screen (x, y) lands at panel (y, 1279-x), tulipcc's Tab5 port's
 * orientation (its PPA rotation is the same 90 degrees counter-clockwise),
 * which puts the top of the picture on the long edge away from the
 * USB-C port. */
#define PANEL_ROT        90
#define SCREEN_W         LCD_H
#define SCREEN_H         LCD_W
/* 5.0" across 1280x720 = 294 dpi, reported with the size so ui.SCALE
 * sizes the chrome for a fingertip (1.75) rather than for the 7". */
#define PANEL_DPI        294
#define ST712X_ADDR      0x55

#elif TULIP_PANEL == TULIP_WIDE

/* 630 x 1980 x 60.1Hz = 75MHz. Timings from waveshare/esp_lcd_ota7290b,
 * which mainline Linux's panel driver agrees with on every number. */
#define LCD_W            480
#define LCD_H            1920
#define DSI_LANE_MBPS    1300
#define DPI_CLK_MHZ      75
#define TIM_HPW          50
#define TIM_HBP          50
#define TIM_HFP          50
#define TIM_VPW          20
#define TIM_VBP          20
#define TIM_VFP          20
/* No GPIO at all: the backlight is a register on the panel's own I2C
 * housekeeping chip and so is the reset. Both jumpers (4/5, moved off
 * the FS-USB PHY pins for the EK79007) can come off the board. */
#define PANEL_I2C_ADDR   0x45
#define PANEL_REG_POWER  0x95
#define PANEL_REG_BL     0x96
/* The touch controller is not mounted 180 deg from the panel here. */
#define TOUCH_FLIP       0

/* LANDSCAPE ON A PORTRAIT PANEL. The 8.8" scans out 480x1920 and cannot
 * be told otherwise — it is a video-mode panel with no frame memory to
 * transpose, which is why even Waveshare's Raspberry Pi instructions
 * reach for the compositor's `rotate=90` rather than a panel register.
 * So surfer composes 1920x480 and its P4 hal turns each dirty rect on
 * the way to the scanout (surf_hal_p4_cfg.rotation).
 *
 * 90 or 270 depending on which end of the strip is up; the picture and
 * the finger have to agree, so PANEL_ROT is the ONE place either is
 * decided. */
#define PANEL_ROT        90
#define SCREEN_W         LCD_H     /* what surfer composes, and what */
#define SCREEN_H         LCD_W     /* ui.W/ui.H must say */

#else  /* TULIP_NORMAL */

#define LCD_W            1024
#define LCD_H            600
#define DSI_LANE_MBPS    1000
#define DPI_CLK_MHZ      52
#define TIM_HPW          10
#define TIM_HBP          160
#define TIM_HFP          160
#define TIM_VPW          1
#define TIM_VBP          23
#define TIM_VFP          12
#if TULIP_BOARD_ELECROW_V1
/* THE 9.0" PANEL IS AN EK79007 TOO, and these are Elecrow's numbers
 * (their v01 test firmware, sent 2026-12-14): the 7"'s porches, its
 * init table, but a 70-pixel HSYNC and a 10-line VSYNC where the 7"
 * has 10 and 1. The module's own datasheet (M090HKI30-A01 /
 * WD090SKM30AC-T2) has its timing table as a picture, so this is the
 * vendor's working config rather than the panel maker's. They run it
 * at 51 MHz, which is 55.9 Hz over the longer line; 55 MHz holds the
 * 60 Hz everything else here is paced for (1414 x 645 x 60.3). If the
 * glass misbehaves, 51 is their known-good clock.
 *
 * TOUCH_FLIP: the EV board's panel sits 180 deg from its touch
 * controller, and nothing says this one does; read it off the first
 * touch on the glass. */
#undef  DPI_CLK_MHZ
#undef  TIM_HPW
#undef  TIM_VPW
#define DPI_CLK_MHZ      55
#define TIM_HPW          70
#define TIM_VPW          10
#define PIN_BACKLIGHT    BOARD_LCD_BL_PWM
#define PIN_LCD_RST      BOARD_LCD_RST
#define TOUCH_FLIP       0
#else
#define PIN_BACKLIGHT    4     /* jumpered off 26: FS-USB D- */
#define PIN_LCD_RST      5     /* jumpered off 27: FS-USB D+ */
#define TOUCH_FLIP       1
#endif
#define PANEL_ROT        0
#define SCREEN_W         LCD_W
#define SCREEN_H         LCD_H

#endif
/* ten contacts: what the GT911's count nibble and the ST712x's slot
 * register can say -- see touch_poll_multi for why it is ten */
#define MAX_CONTACTS 10
#define GT911_REG_STATUS 0x814E
#define GT911_REG_POINT  0x8150
#define GT911_REG_TRACK  0x814F   /* track-id byte precedes each point */

static struct {
    esp_lcd_panel_handle_t panel;
    i2c_master_bus_handle_t bus;      /* controller 1: touch AND, on the
                                       * 8.8", the panel's own housekeeping
                                       * chip. Made once, because the second
                                       * caller of i2c_new_master_bus gets
                                       * nothing — i2c_shell.c's lesson, on
                                       * the other controller. */
    i2c_master_dev_handle_t touch;
    uint16_t                touch_addr;   /* where the GT911 answered; 0 = none */
#if TULIP_PANEL == TULIP_WIDE
    i2c_master_dev_handle_t pmic;     /* 0x45: panel power + backlight */
#endif
#if TULIP_BOARD_TAB5
    int                     tab5_rev;     /* TAB5_* below; 0 = nothing answered */
    uint8_t                 touch_slots;  /* the ST712x's report count */
#endif
} P;

#if TULIP_BOARD_TAB5
#define TAB5_V1_GT911    1
#define TAB5_V2_ST7123   2
#define TAB5_V2_ST7121   3
#endif

/* The display bus has to exist before display_init(), because on the
 * 8.8" the panel is powered up over it — so this is no longer something
 * touch_init() can own. */
static esp_err_t disp_i2c_init(void)
{
    if (P.bus)
        return ESP_OK;
#if BOARD_TOUCH_ON_SHELL
    /* ONE bus on this board, and it is the shell's: making a second
     * master on the same two pins would fight the first */
    return shell_i2c_bus(&P.bus);
#else
    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = 1,
        .sda_io_num = PIN_I2C_SDA,
        .scl_io_num = PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    return i2c_new_master_bus(&bus_cfg, &P.bus);
#endif
}

/* ---- EK79007 init: PAD_CONTROL for 2-lane, vendor registers, sleep-out
 * (sequence from espressif/esp_lcd_ek79007, Apache-2.0) ---- */
/* ---- backlight ------------------------------------------------------
 *
 * ONE ENABLE PIN, dimmed with LEDC rather than switched with gpio_set_level.
 *
 * PWM FREQUENCY IS THE THING TO GET RIGHT and it is not a free choice:
 * too low and a panel you stare at flickers, and the backlight inductor
 * can sing — which on a machine whose whole point is making music would
 * be its own bug. 20 kHz is above hearing and far above flicker.
 *
 * THE DUTY IS GAMMA'D, NOT LINEAR. Perceived brightness goes roughly as
 * duty^(1/2.2), so a linear slider spends most of its travel doing
 * nothing and then falls off a cliff at the bottom. Squaring it back
 * (level^2.2) makes the control feel proportional to what the eye sees.
 *
 * AND IT NEVER REACHES ZERO. A screen you cannot read is a screen you
 * cannot find the brightness control on — the floor is what makes this
 * safe to expose to a slider at all.
 *
 * If ledc refuses (a clock that cannot make this frequency at this
 * resolution), fall back to the plain on/off GPIO: a lit screen with no
 * dimming beats a dark one. */
/* ...ALL OF WHICH IS THE EK79007's STORY. The 8.8" has no backlight pin:
 * its brightness is one byte in a register (0x45:0x96, 0x00..0xFF), so
 * there is no frequency to choose and nothing to sing. The gamma and the
 * floor still apply — they are facts about eyes and about LED drivers,
 * not about how the level gets there. */
#define BL_TIMER      LEDC_TIMER_0
#define BL_CHANNEL    LEDC_CHANNEL_0
#define BL_MODE       LEDC_LOW_SPEED_MODE
#define BL_RES        LEDC_TIMER_10_BIT
#define BL_MAX        ((1 << 10) - 1)
#define BL_HZ         20000
/* FULL BRIGHTNESS IS NOT ALWAYS FULL DUTY. On the Tab5 a backlight at
 * 100% plus the C6 transmitting (a wifi scan) sags the 3V3 rail far
 * enough to trip the P4's brownout detector, measured 2026-12-18 on USB
 * power: 3 resets out of 3 at 100% duty, none at 79% (level 0.9). So
 * the board can cap the duty, and level 1.0 means the cap: the slider
 * keeps its whole travel and simply tops out lower. */
#ifdef BOARD_BL_DUTY_CAP
#define BL_TOP        ((float)BL_MAX * (BOARD_BL_DUTY_CAP))
#else
#define BL_TOP        ((float)BL_MAX)
#endif
/* NEVER DARKER THAN THIS, and the number is MEASURED, not chosen.
 * 0.06 was a guess and it was wrong: on this panel 0.1 is already fully
 * dark — the backlight driver stops sustaining the LED somewhere under
 * ~1-2% duty, and 0.1 gamma'd is 0.63%. 0.20 gamma's to 2.9%, which
 * lights reliably with margin.
 *
 * Reported off the bench ("0.1 makes it go off"), which is the only
 * place this could have come from: nothing about the pin, the timer or
 * the duty says where an LED driver gives up. */
#if TULIP_PANEL == TULIP_WIDE
/* UNMEASURED, unlike the 0.20 below — nothing here knows where this
 * panel's LED driver gives up. Measure it on the bench and raise it. */
#define BL_FLOOR      0.05f
#else
#define BL_FLOOR      0.20f
#endif

static bool bl_pwm;                  /* false = we fell back to on/off */
static float bl_level = 1.0f;

#if TULIP_PANEL == TULIP_WIDE

/* register write: [reg, val], the shape waveshare's i2c_bus_write_bytes
 * puts on the wire */
static esp_err_t panel_i2c_write(uint8_t reg, uint8_t val)
{
    uint8_t frame[2] = {reg, val};
    if (!P.pmic)
        return ESP_ERR_INVALID_STATE;
    return i2c_master_transmit(P.pmic, frame, 2, 100);
}

static void backlight_apply(void)
{
    float v = bl_level;
    if (v > 0.0f && v < BL_FLOOR)
        v = BL_FLOOR;
    uint32_t duty = (uint32_t)(powf(v, 2.2f) * 255.0f + 0.5f);
    if (duty > 255)
        duty = 255;
    panel_i2c_write(PANEL_REG_BL, (uint8_t)duty);
}

static void backlight_init(void)
{
    bl_pwm = true;                   /* a real 0..255 dimmer, over i2c */
    backlight_apply();
}

#else  /* TULIP_NORMAL */

static void backlight_apply(void)
{
    if (!bl_pwm) {
        gpio_set_level(PIN_BACKLIGHT, bl_level > 0.0f ? 1 : 0);
        return;
    }
    float v = bl_level;
    if (v > 0.0f && v < BL_FLOOR)
        v = BL_FLOOR;
    uint32_t duty = (uint32_t)(powf(v, 2.2f) * BL_TOP + 0.5f);
    if (duty > BL_MAX)
        duty = BL_MAX;
    ledc_set_duty(BL_MODE, BL_CHANNEL, duty);
    ledc_update_duty(BL_MODE, BL_CHANNEL);
}

static void backlight_init(void)
{
    ledc_timer_config_t t = {
        .speed_mode = BL_MODE,
        .duty_resolution = BL_RES,
        .timer_num = BL_TIMER,
        .freq_hz = BL_HZ,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ledc_channel_config_t c = {
        .gpio_num = PIN_BACKLIGHT,
        .speed_mode = BL_MODE,
        .channel = BL_CHANNEL,
        .timer_sel = BL_TIMER,
        .duty = (uint32_t)BL_TOP,
        .hpoint = 0,
    };
    if (ledc_timer_config(&t) == ESP_OK && ledc_channel_config(&c) == ESP_OK) {
        bl_pwm = true;
    } else {
        gpio_config_t bl = {
            .mode = GPIO_MODE_OUTPUT,
            .pin_bit_mask = 1ULL << PIN_BACKLIGHT,
        };
        gpio_config(&bl);
        ESP_LOGW(TAG, "backlight: no ledc, on/off only");
    }
    backlight_apply();
}

#endif

/* 0.0 .. 1.0. Returns what was actually set (the floor may raise it). */
float surfer_p4_backlight(float level)
{
    if (level < 0.0f)
        level = 0.0f;
    if (level > 1.0f)
        level = 1.0f;
    bl_level = level;
    backlight_apply();
    return bl_level;
}

float surfer_p4_backlight_get(void) { return bl_level; }

#if TULIP_PANEL == TULIP_WIDE

/* THE PANEL IS POWERED UP OVER I2C, BEFORE ANY DSI EXISTS. 0x95 is the
 * power/reset sequence (which is why this panel needs no reset pin) and
 * 0x96 is the backlight — brought up dark and then lit, so the first
 * thing anyone sees is not a frame of noise. Sequence and delays from
 * waveshare/esp_lcd_ota7290b. */
static esp_err_t ota7290b_power_on(void)
{
    ESP_RETURN_ON_ERROR(disp_i2c_init(), TAG, "i2c bus");
    if (!P.pmic) {
        i2c_device_config_t dev = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = PANEL_I2C_ADDR,
            .scl_speed_hz = 100000,
        };
        ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(P.bus, &dev, &P.pmic),
                            TAG, "panel 0x45");
    }
    ESP_RETURN_ON_ERROR(panel_i2c_write(PANEL_REG_POWER, 0x11), TAG, "pwr 1");
    ESP_RETURN_ON_ERROR(panel_i2c_write(PANEL_REG_POWER, 0x17), TAG, "pwr 2");
    ESP_RETURN_ON_ERROR(panel_i2c_write(PANEL_REG_BL, 0x00), TAG, "bl off");
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_RETURN_ON_ERROR(panel_i2c_write(PANEL_REG_BL, 0xFF), TAG, "bl on");
    vTaskDelay(pdMS_TO_TICKS(1000));
    return ESP_OK;
}

/* ...and then the DSI half is three standard DCS commands. There is no
 * vendor register block: unlike the EK79007, the lane count is not
 * something this panel has to be told.
 *
 * Waveshare's driver reads the ID (0x04) first; we do not. A DSI read is
 * the one call in that sequence that can fail on its own terms, and it
 * tells us nothing we would act on. */
static esp_err_t ota7290b_init_cmds(esp_lcd_panel_io_handle_t io)
{
    uint8_t madctl = 0x00;
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x36, &madctl, 1), TAG,
                        "madctl");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x11, NULL, 0), TAG,
                        "sleep out");
    vTaskDelay(pdMS_TO_TICKS(120));
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x29, NULL, 0), TAG,
                        "display on");
    vTaskDelay(pdMS_TO_TICKS(20));
    return ESP_OK;
}

#else  /* TULIP_NORMAL */

static esp_err_t ek79007_init_cmds(esp_lcd_panel_io_handle_t io)
{
    static const struct { uint8_t cmd, val; } regs[] = {
        {0xB2, 0x10},  /* PAD_CONTROL: 2-lane DSI */
        {0x80, 0x8B}, {0x81, 0x78}, {0x82, 0x84}, {0x83, 0x88},
        {0x84, 0xA8}, {0x85, 0xE3}, {0x86, 0x88},
    };
    for (size_t i = 0; i < sizeof regs / sizeof regs[0]; i++)
        ESP_RETURN_ON_ERROR(
            esp_lcd_panel_io_tx_param(io, regs[i].cmd, &regs[i].val, 1), TAG,
            "ek79007 reg");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x11, NULL, 0), TAG,
                        "sleep out");
    vTaskDelay(pdMS_TO_TICKS(120));
    return ESP_OK;
}

#endif

/* A 16-bit, big-endian register read on the touch bus: the GT911's
 * addressing, and the ST712x's too. */
static esp_err_t reg16_read(i2c_master_dev_handle_t dev, uint16_t reg,
                            uint8_t *buf, size_t len)
{
    uint8_t addr[2] = {(uint8_t)(reg >> 8), (uint8_t)reg};
#if BOARD_TOUCH_ON_SHELL
    /* the shell bus's interrupt is on SHELL_I2C_CORE and this runs on
     * the MicroPython task's -- i2c_shell.c's post-before-drain race,
     * so the read goes round by a worker on the right core */
    return shell_i2c_read(dev, addr, 2, buf, len, 50);
#else
    return i2c_master_transmit_receive(dev, addr, 2, buf, len, 50);
#endif
}

#if TULIP_BOARD_TAB5

/* ---- ST7121 init (espressif/esp_lcd_st7121 1.0.1, Apache-2.0) --------
 *
 * The vendor's table, as its driver sends it: a DCS command and its
 * parameters, 5 ms apart, after a software reset. Byte for byte; there is
 * nothing in it a datasheet explains. The trailing SLPOUT / DISPON / TE
 * are the standard three. */
typedef struct {
    uint8_t cmd;
    uint8_t len;
    uint8_t delay_ms;
    const uint8_t *data;
} lcd_cmd_t;

#define LC(c, d, ...) {c, sizeof((const uint8_t[]){__VA_ARGS__}), d, (const uint8_t[]){__VA_ARGS__}}

static const lcd_cmd_t st7121_init[] = {
    LC(0x60, 0, 0x71, 0x21, 0xA2),
    LC(0x60, 0, 0x71, 0x21, 0xA3),
    LC(0x60, 0, 0x71, 0x21, 0xA4),
    LC(0x78, 0, 0x21),
    LC(0x79, 0, 0xEF),
    LC(0xA4, 0, 0x31),
    LC(0xB7, 0, 0x00, 0x00, 0x5F, 0x5F, 0x44, 0x1A),
    LC(0xB0, 0, 0x22, 0x6B, 0x11, 0x89, 0x25, 0x43, 0x43),
    LC(0xBF, 0, 0xA7, 0xA7),
    LC(0xA5, 0, 0xF0, 0x03),
    LC(0xD7, 0, 0x10, 0x2C, 0x14, 0x2A, 0x80, 0x80),
    LC(0x90, 0, 0x71, 0x23, 0x5A, 0x20, 0x24, 0x11, 0x21),
    LC(0xA3, 0,
       0x80, 0x01, 0x8C, 0xFF, 0x45, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46, 0x00,
       0x00, 0x1E, 0x5C, 0x1E, 0x80, 0x10, 0x00, 0x05, 0x00, 0x00, 0x00, 0x00,
       0x00, 0x46, 0x00, 0x00, 0x1E, 0x5C, 0x1E, 0x80, 0x10, 0xEF, 0x58, 0x00,
       0x00, 0x00, 0xFF),
    LC(0xA6, 0,
       0x0A, 0x00, 0x24, 0x71, 0x36, 0x00, 0x00, 0x00, 0x68, 0x68, 0x91, 0xFF,
       0x00, 0x24, 0x71, 0x37, 0x00, 0x00, 0x00, 0x68, 0x68, 0x91, 0xFF, 0x00,
       0x24, 0x71, 0x00, 0x00, 0x00, 0x00, 0x68, 0x68, 0x91, 0xFF, 0x00, 0x2C,
       0x71, 0x00, 0x01, 0x00, 0x00, 0x68, 0x68, 0xFF, 0xFF, 0x00, 0x08, 0x80,
       0x08, 0x80, 0x06, 0x00, 0x00, 0x00, 0x00),
    LC(0xA7, 0,
       0x1A, 0x1A, 0xC0, 0x64, 0x40, 0x04, 0x15, 0x40, 0x00, 0x40, 0x00, 0x68,
       0x68, 0x91, 0xFF, 0x08, 0x80, 0x64, 0x40, 0x26, 0x37, 0x40, 0x00, 0x00,
       0x00, 0x68, 0x68, 0x91, 0xFF, 0x08, 0x80, 0x64, 0x40, 0x8C, 0x9D, 0x40,
       0x00, 0x00, 0x00, 0x68, 0x68, 0x91, 0xFF, 0x08, 0x80, 0x64, 0x40, 0xAE,
       0xBF, 0x00, 0x00, 0x20, 0x00, 0x68, 0x68, 0x91, 0xFF, 0x08, 0x80, 0x79),
    LC(0xAC, 0,
       0x1D, 0x18, 0x19, 0x1D, 0x18, 0x19, 0x04, 0x1C, 0x1D, 0x08, 0x0A, 0x10,
       0x12, 0x0C, 0x0E, 0x14, 0x16, 0x00, 0x1D, 0x1D, 0x1D, 0x1D, 0x1D, 0x18,
       0x19, 0x1D, 0x18, 0x19, 0x06, 0x1C, 0x1D, 0x09, 0x0B, 0x11, 0x13, 0x0D,
       0x0F, 0x15, 0x17, 0x02, 0x1D, 0x1D, 0x1D, 0x1D),
    LC(0xAD, 0,
       0x0C, 0x40, 0x46, 0x00, 0x07, 0x4B, 0x4B, 0xFF, 0xFF, 0xF0, 0x40, 0x0E,
       0x01, 0x07, 0x42, 0x42, 0xFF, 0xFF, 0x01, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF),
    LC(0xAE, 0, 0xF0, 0xFF, 0x03, 0xF0, 0xFF, 0x03, 0x00),
    LC(0xB2, 0,
       0x15, 0x19, 0x05, 0x23, 0x49, 0x2D, 0x03, 0x2E, 0x5C, 0xD2, 0xFF, 0x10,
       0x60, 0xFD, 0x20, 0xC0, 0x00),
    LC(0xE8, 0,
       0x20, 0x60, 0x04, 0x8E, 0x8E, 0x3E, 0x04, 0xDC, 0xDC, 0x3E, 0x06, 0xFA,
       0x26, 0x3E),
    LC(0x75, 0, 0x03, 0x04),
    LC(0xE7, 0,
       0x4B, 0x00, 0x00, 0xBE, 0x4B, 0x8C, 0x20, 0x1A, 0xF0, 0x7D, 0x14, 0x7D,
       0x14, 0x7D, 0x14, 0x7D, 0x14, 0xFF, 0x00, 0x32, 0x30, 0x73, 0x00, 0x00,
       0xC8, 0x6A, 0xFF, 0x5A, 0x64, 0x38, 0x88, 0x15, 0xB1, 0x01, 0x01, 0x64,
       0x01, 0x01, 0x7C, 0xFF, 0x1A, 0x51),
    LC(0xE1, 0, 0x0C, 0x0C),
    LC(0xEA, 0, 0x15, 0x00, 0x01),
    LC(0xC8, 0,
       0x00, 0x00, 0x04, 0x08, 0x10, 0x00, 0x1F, 0x01, 0x39, 0x3E, 0x00, 0x78,
       0x06, 0xE2, 0x02, 0x11, 0x33, 0x01, 0x7A, 0x0D, 0x21, 0xC4, 0x0B, 0x19,
       0x08, 0x32, 0xA0, 0x08, 0x1A, 0x0A, 0xF3, 0x7F, 0x0E, 0xC5, 0xE8, 0x03,
       0xFF),
    LC(0xC9, 0,
       0x00, 0x00, 0x04, 0x08, 0x10, 0x00, 0x1F, 0x01, 0x39, 0x3E, 0x00, 0x78,
       0x06, 0xE2, 0x02, 0x11, 0x33, 0x01, 0x7A, 0x0D, 0x21, 0xC4, 0x0B, 0x19,
       0x08, 0x32, 0xA0, 0x08, 0x1A, 0x0A, 0xF3, 0x7F, 0x0E, 0xC5, 0xE8, 0x03,
       0xFF),
    LC(0x60, 0, 0x71, 0x21, 0x00),
    {0x11, 0, 120, NULL},   /* SLPOUT, and the 120 ms before DISPON */
    {0x29, 0, 0, NULL},     /* DISPON */
    LC(0x35, 0, 0x00),      /* TE on */
};

static esp_err_t st7121_init_cmds(esp_lcd_panel_io_handle_t io)
{
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x01, NULL, 0), TAG,
                        "swreset");
    vTaskDelay(pdMS_TO_TICKS(120));
    for (size_t i = 0; i < sizeof st7121_init / sizeof st7121_init[0]; i++) {
        const lcd_cmd_t *c = &st7121_init[i];
        ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, c->cmd, c->data, c->len),
                            TAG, "st7121 0x%02x", c->cmd);
        vTaskDelay(pdMS_TO_TICKS(c->delay_ms + 5));
    }
    return ESP_OK;
}

/* ---- ILI9881C init: the v1 Tab5's panel ----------------------------
 *
 * M5Stack's table from their Tab5 BSP (espressif/m5stack_tab5,
 * priv_include/disp_init_data.h, Apache-2.0), converted row for row by
 * a script rather than by hand: 195 commands on four register pages,
 * nothing in it a datasheet explains. What runs before it is what
 * espressif/esp_lcd_ili9881c's own init sends ahead of a vendor table:
 * the lane count on page 1 (0x03 = two lanes), back to page 0, SLPOUT,
 * then MADCTL (RGB order, no mirror) and COLMOD (0x55, RGB565). The
 * table ends on page 0 with TE, 0xFE and DISPON. */
static const lcd_cmd_t ili9881c_init[] = {
    LC(0xFF, 0, 0x98, 0x81, 0x01),
    LC(0xB7, 0, 0x03),
    LC(0xFF, 0, 0x98, 0x81, 0x03),
    LC(0x01, 0, 0x00),
    LC(0x02, 0, 0x00),
    LC(0x03, 0, 0x73),
    LC(0x04, 0, 0x00),
    LC(0x05, 0, 0x00),
    LC(0x06, 0, 0x08),
    LC(0x07, 0, 0x00),
    LC(0x08, 0, 0x00),
    LC(0x09, 0, 0x1B),
    LC(0x0A, 0, 0x01),
    LC(0x0B, 0, 0x01),
    LC(0x0C, 0, 0x0D),
    LC(0x0D, 0, 0x01),
    LC(0x0E, 0, 0x01),
    LC(0x0F, 0, 0x26),
    LC(0x10, 0, 0x26),
    LC(0x11, 0, 0x00),
    LC(0x12, 0, 0x00),
    LC(0x13, 0, 0x02),
    LC(0x14, 0, 0x00),
    LC(0x15, 0, 0x00),
    LC(0x16, 0, 0x00),
    LC(0x17, 0, 0x00),
    LC(0x18, 0, 0x00),
    LC(0x19, 0, 0x00),
    LC(0x1A, 0, 0x00),
    LC(0x1B, 0, 0x00),
    LC(0x1C, 0, 0x00),
    LC(0x1D, 0, 0x00),
    LC(0x1E, 0, 0x40),
    LC(0x1F, 0, 0x00),
    LC(0x20, 0, 0x06),
    LC(0x21, 0, 0x01),
    LC(0x22, 0, 0x00),
    LC(0x23, 0, 0x00),
    LC(0x24, 0, 0x00),
    LC(0x25, 0, 0x00),
    LC(0x26, 0, 0x00),
    LC(0x27, 0, 0x00),
    LC(0x28, 0, 0x33),
    LC(0x29, 0, 0x03),
    LC(0x2A, 0, 0x00),
    LC(0x2B, 0, 0x00),
    LC(0x2C, 0, 0x00),
    LC(0x2D, 0, 0x00),
    LC(0x2E, 0, 0x00),
    LC(0x2F, 0, 0x00),
    LC(0x30, 0, 0x00),
    LC(0x31, 0, 0x00),
    LC(0x32, 0, 0x00),
    LC(0x33, 0, 0x00),
    LC(0x34, 0, 0x00),
    LC(0x35, 0, 0x00),
    LC(0x36, 0, 0x00),
    LC(0x37, 0, 0x00),
    LC(0x38, 0, 0x00),
    LC(0x39, 0, 0x00),
    LC(0x3A, 0, 0x00),
    LC(0x3B, 0, 0x00),
    LC(0x3C, 0, 0x00),
    LC(0x3D, 0, 0x00),
    LC(0x3E, 0, 0x00),
    LC(0x3F, 0, 0x00),
    LC(0x40, 0, 0x00),
    LC(0x41, 0, 0x00),
    LC(0x42, 0, 0x00),
    LC(0x43, 0, 0x00),
    LC(0x44, 0, 0x00),
    LC(0x50, 0, 0x01),
    LC(0x51, 0, 0x23),
    LC(0x52, 0, 0x45),
    LC(0x53, 0, 0x67),
    LC(0x54, 0, 0x89),
    LC(0x55, 0, 0xAB),
    LC(0x56, 0, 0x01),
    LC(0x57, 0, 0x23),
    LC(0x58, 0, 0x45),
    LC(0x59, 0, 0x67),
    LC(0x5A, 0, 0x89),
    LC(0x5B, 0, 0xAB),
    LC(0x5C, 0, 0xCD),
    LC(0x5D, 0, 0xEF),
    LC(0x5E, 0, 0x11),
    LC(0x5F, 0, 0x02),
    LC(0x60, 0, 0x00),
    LC(0x61, 0, 0x07),
    LC(0x62, 0, 0x06),
    LC(0x63, 0, 0x0E),
    LC(0x64, 0, 0x0F),
    LC(0x65, 0, 0x0C),
    LC(0x66, 0, 0x0D),
    LC(0x67, 0, 0x02),
    LC(0x68, 0, 0x02),
    LC(0x69, 0, 0x02),
    LC(0x6A, 0, 0x02),
    LC(0x6B, 0, 0x02),
    LC(0x6C, 0, 0x02),
    LC(0x6D, 0, 0x02),
    LC(0x6E, 0, 0x02),
    LC(0x6F, 0, 0x02),
    LC(0x70, 0, 0x02),
    LC(0x71, 0, 0x02),
    LC(0x72, 0, 0x02),
    LC(0x73, 0, 0x05),
    LC(0x74, 0, 0x01),
    LC(0x75, 0, 0x02),
    LC(0x76, 0, 0x00),
    LC(0x77, 0, 0x07),
    LC(0x78, 0, 0x06),
    LC(0x79, 0, 0x0E),
    LC(0x7A, 0, 0x0F),
    LC(0x7B, 0, 0x0C),
    LC(0x7C, 0, 0x0D),
    LC(0x7D, 0, 0x02),
    LC(0x7E, 0, 0x02),
    LC(0x7F, 0, 0x02),
    LC(0x80, 0, 0x02),
    LC(0x81, 0, 0x02),
    LC(0x82, 0, 0x02),
    LC(0x83, 0, 0x02),
    LC(0x84, 0, 0x02),
    LC(0x85, 0, 0x02),
    LC(0x86, 0, 0x02),
    LC(0x87, 0, 0x02),
    LC(0x88, 0, 0x02),
    LC(0x89, 0, 0x05),
    LC(0x8A, 0, 0x01),
    LC(0xFF, 0, 0x98, 0x81, 0x04),
    LC(0x38, 0, 0x01),
    LC(0x39, 0, 0x00),
    LC(0x6C, 0, 0x15),
    LC(0x6E, 0, 0x1A),
    LC(0x6F, 0, 0x25),
    LC(0x3A, 0, 0xA4),
    LC(0x8D, 0, 0x20),
    LC(0x87, 0, 0xBA),
    LC(0x3B, 0, 0x98),
    LC(0xFF, 0, 0x98, 0x81, 0x01),
    LC(0x22, 0, 0x0A),
    LC(0x31, 0, 0x00),
    LC(0x50, 0, 0x6B),
    LC(0x51, 0, 0x66),
    LC(0x53, 0, 0x73),
    LC(0x55, 0, 0x8B),
    LC(0x60, 0, 0x1B),
    LC(0x61, 0, 0x01),
    LC(0x62, 0, 0x0C),
    LC(0x63, 0, 0x00),
    LC(0xA0, 0, 0x00),
    LC(0xA1, 0, 0x15),
    LC(0xA2, 0, 0x1F),
    LC(0xA3, 0, 0x13),
    LC(0xA4, 0, 0x11),
    LC(0xA5, 0, 0x21),
    LC(0xA6, 0, 0x17),
    LC(0xA7, 0, 0x1B),
    LC(0xA8, 0, 0x6B),
    LC(0xA9, 0, 0x1E),
    LC(0xAA, 0, 0x2B),
    LC(0xAB, 0, 0x5D),
    LC(0xAC, 0, 0x19),
    LC(0xAD, 0, 0x14),
    LC(0xAE, 0, 0x4B),
    LC(0xAF, 0, 0x1D),
    LC(0xB0, 0, 0x27),
    LC(0xB1, 0, 0x49),
    LC(0xB2, 0, 0x5D),
    LC(0xB3, 0, 0x39),
    LC(0xC0, 0, 0x00),
    LC(0xC1, 0, 0x01),
    LC(0xC2, 0, 0x0C),
    LC(0xC3, 0, 0x11),
    LC(0xC4, 0, 0x15),
    LC(0xC5, 0, 0x28),
    LC(0xC6, 0, 0x1B),
    LC(0xC7, 0, 0x1C),
    LC(0xC8, 0, 0x62),
    LC(0xC9, 0, 0x1C),
    LC(0xCA, 0, 0x29),
    LC(0xCB, 0, 0x60),
    LC(0xCC, 0, 0x16),
    LC(0xCD, 0, 0x17),
    LC(0xCE, 0, 0x4A),
    LC(0xCF, 0, 0x23),
    LC(0xD0, 0, 0x24),
    LC(0xD1, 0, 0x4F),
    LC(0xD2, 0, 0x5F),
    LC(0xD3, 0, 0x39),
    LC(0xFF, 0, 0x98, 0x81, 0x00),
    {0x35, 0, 0, NULL},
    {0xFE, 0, 0, NULL},
    {0x29, 0, 0, NULL},
};

static esp_err_t ili9881c_init_cmds(esp_lcd_panel_io_handle_t io)
{
    static const uint8_t page1[] = {0x98, 0x81, 0x01};
    static const uint8_t page0[] = {0x98, 0x81, 0x00};
    static const uint8_t lanes2 = 0x03, madctl = 0x00, colmod = 0x55;
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x01, NULL, 0), TAG,
                        "swreset");
    vTaskDelay(pdMS_TO_TICKS(20));
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0xFF, page1, 3), TAG, "page1");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0xB7, &lanes2, 1), TAG, "lanes");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0xFF, page0, 3), TAG, "page0");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x11, NULL, 0), TAG, "slpout");
    vTaskDelay(pdMS_TO_TICKS(120));
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x36, &madctl, 1), TAG, "madctl");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, 0x3A, &colmod, 1), TAG, "colmod");
    for (size_t i = 0; i < sizeof ili9881c_init / sizeof ili9881c_init[0]; i++) {
        const lcd_cmd_t *c = &ili9881c_init[i];
        ESP_RETURN_ON_ERROR(esp_lcd_panel_io_tx_param(io, c->cmd, c->data, c->len),
                            TAG, "ili9881c 0x%02x", c->cmd);
        if (c->delay_ms)
            vTaskDelay(pdMS_TO_TICKS(c->delay_ms));
    }
    /* INVOFF: the BSP's esp_lcd_panel_invert_color(false) */
    return esp_lcd_panel_io_tx_param(io, 0x20, NULL, 0);
}

/* WHICH TAB5 THIS IS, decided by what answers once the panel and touch
 * resets are released. Polled to a deadline, because neither controller
 * answers the instant it leaves reset, and timing out is not a degraded
 * answer but the wrong panel brought up in silence -- tulipcc's Tab5
 * port learned both halves of that. The ST712x is asked for its touch
 * firmware version rather than probed: a cold ST712x does not ACK a
 * zero-length write, but it does answer a read, and the version is how
 * M5's own BSP tells the ST7121 (1) from the ST7123. */
static int tab5_detect(void)
{
    i2c_master_dev_handle_t st = NULL, gt = NULL;
    i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .scl_speed_hz = 400000,
    };
    cfg.device_address = ST712X_ADDR;
    i2c_master_bus_add_device(P.bus, &cfg, &st);
    cfg.device_address = GT911_ADDR_ALT;
    i2c_master_bus_add_device(P.bus, &cfg, &gt);
    int rev = 0;
    int64_t deadline = esp_timer_get_time() + 3000000;
    while (!rev && esp_timer_get_time() < deadline) {
        uint8_t fw = 0;
        if (st && reg16_read(st, 0x0000, &fw, 1) == ESP_OK) {
            rev = fw == 1 ? TAB5_V2_ST7121 : TAB5_V2_ST7123;
            ESP_LOGI(TAG, "tab5: ST712x touch firmware %u", fw);
        } else if (gt && shell_i2c_ping(gt, 20) == ESP_OK) {
            rev = TAB5_V1_GT911;
        } else {
            vTaskDelay(pdMS_TO_TICKS(25));
        }
    }
    if (st) i2c_master_bus_rm_device(st);
    if (gt) i2c_master_bus_rm_device(gt);
    static const char *names[] = {"nothing answered", "v1 (ILI9881C + GT911)",
                                  "v2 (ST7123)", "v2 (ST7121)"};
    ESP_LOGI(TAG, "tab5: %s", names[rev]);
    if (rev == TAB5_V2_ST7123)
        ESP_LOGE(TAG, "tab5: the ST7123 panel is not brought up by this "
                      "build; this one will stay blank");
    return rev;
}

#endif /* TULIP_BOARD_TAB5 */

static esp_err_t display_init(void)
{
#if TULIP_BOARD_TAB5
    /* i2c first here too: the panel's reset and the radio's, speaker's
     * and USB's power are all on the IO expanders, and which panel this
     * is can only be asked over the bus once its reset is released */
    ESP_RETURN_ON_ERROR(disp_i2c_init(), TAG, "i2c bus");
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io expanders");
    ESP_RETURN_ON_ERROR(tab5_panel_reset(), TAG, "panel reset");
    P.tab5_rev = tab5_detect();
#elif TULIP_PANEL == TULIP_WIDE
    /* i2c first: this panel is switched on before there is any DSI */
    ESP_RETURN_ON_ERROR(ota7290b_power_on(), TAG, "panel power");
#endif

    /* DSI PHY power */
    esp_ldo_channel_handle_t ldo = NULL;
    esp_ldo_channel_config_t ldo_cfg = {
        .chan_id = DSI_LDO_CHAN,
        .voltage_mv = DSI_LDO_MV,
    };
    ESP_RETURN_ON_ERROR(esp_ldo_acquire_channel(&ldo_cfg, &ldo), TAG, "ldo");

    esp_lcd_dsi_bus_handle_t bus = NULL;
    /* phy_clk_src is deliberately left 0 = "let IDF choose". It is the
     * PHY's PLL *reference* clock, and the valid sources differ by chip
     * revision: v1.x wants PLL_F20M, v3.x wants XTAL. esp_lcd_new_dsi_bus
     * already branches on the configured minimum revision when the field
     * is 0, so one line covers both boards.
     *
     * Do NOT put MIPI_DSI_PHY_CLK_SRC_DEFAULT back here. On IDF >= 5.5.3
     * that name is a compatibility #define for ..._PLLREF_CLK_SRC_DEFAULT
     * _LEGACY (PLL_F20M), which is not a legal reference on v3.x silicon:
     * it compiles fine and then abort()s inside the HAL switch at boot,
     * with no error message because the board logs at ERROR level. */
    int lane_mbps = DSI_LANE_MBPS, dpi_mhz = DPI_CLK_MHZ;
    int hpw = TIM_HPW, hbp = TIM_HBP, hfp = TIM_HFP;
    int vpw = TIM_VPW, vbp = TIM_VBP, vfp = TIM_VFP;
#if TULIP_BOARD_TAB5
    /* THE v1 TAB5's ILI9881C, at M5's BSP numbers: 1 Gbps lanes, 60 MHz,
     * 940 x 1324 total = 48.2 Hz. Slower than the v2's 57.3, and left
     * there -- the frame rate is measured, never assumed, and these are
     * the numbers the panel is known to lock to. */
    if (P.tab5_rev == TAB5_V1_GT911) {
        lane_mbps = 1000;
        dpi_mhz = 60;
        hpw = 40; hbp = 140; hfp = 40;
        vpw = 4;  vbp = 20;  vfp = 20;
    }
#endif
    esp_lcd_dsi_bus_config_t bus_cfg = {
        .bus_id = 0,
        .num_data_lanes = DSI_LANES,
        .lane_bit_rate_mbps = lane_mbps,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_dsi_bus(&bus_cfg, &bus), TAG, "dsi bus");

    esp_lcd_panel_io_handle_t io = NULL;
    esp_lcd_dbi_io_config_t dbi_cfg = {
        .virtual_channel = 0,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_dbi(bus, &dbi_cfg, &io), TAG, "dbi");

#ifdef BOARD_LCD_BL_POWER
    /* the backlight boost's supply switch: unfitted on the first boards
     * (0R across it), driven on anyway so a board that fits it lights */
    gpio_config_t blp = {
        .mode = GPIO_MODE_OUTPUT,
        .pin_bit_mask = 1ULL << BOARD_LCD_BL_POWER,
    };
    gpio_config(&blp);
    gpio_set_level(BOARD_LCD_BL_POWER, 1);
#endif

#if TULIP_PANEL == TULIP_NORMAL && !TULIP_BOARD_TAB5
    /* hardware reset, active low */
    gpio_config_t rst = {
        .mode = GPIO_MODE_OUTPUT,
        .pin_bit_mask = 1ULL << PIN_LCD_RST,
    };
    ESP_RETURN_ON_ERROR(gpio_config(&rst), TAG, "rst gpio");
    gpio_set_level(PIN_LCD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(PIN_LCD_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(PIN_LCD_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(120));
#endif

    /* 3 fbs for the triple-buffer presentation (DESIGN.md §5.2). On the
     * 8.8" that is 3 x 1.8MB of PSRAM against the 7"'s 3 x 1.2MB, and the
     * scanout is 55.3Mpx/s against 37.1 — half as much again, on a board
     * where AMY is already contending for PSRAM. If that shows up as
     * crackle, DPI_CLK_MHZ 50 buys a third of it back at 40Hz. */
    esp_lcd_dpi_panel_config_t dpi_cfg = {
        .virtual_channel = 0,
        .dpi_clk_src = MIPI_DSI_DPI_CLK_SRC_DEFAULT,
        .dpi_clock_freq_mhz = dpi_mhz,
        .pixel_format = LCD_COLOR_PIXEL_FORMAT_RGB565,
        .num_fbs = 3,
        .video_timing = {
            .h_size = LCD_W,
            .v_size = LCD_H,
            .hsync_pulse_width = hpw,
            .hsync_back_porch = hbp,
            .hsync_front_porch = hfp,
            .vsync_pulse_width = vpw,
            .vsync_back_porch = vbp,
            .vsync_front_porch = vfp,
        },
        .flags = {.use_dma2d = true},
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_dpi(bus, &dpi_cfg, &P.panel), TAG, "dpi");

#if TULIP_BOARD_TAB5
    if (P.tab5_rev == TAB5_V1_GT911)
        ESP_RETURN_ON_ERROR(ili9881c_init_cmds(io), TAG, "panel cmds");
    else
        ESP_RETURN_ON_ERROR(st7121_init_cmds(io), TAG, "panel cmds");
#elif TULIP_PANEL == TULIP_WIDE
    ESP_RETURN_ON_ERROR(ota7290b_init_cmds(io), TAG, "panel cmds");
#else
    ESP_RETURN_ON_ERROR(ek79007_init_cmds(io), TAG, "panel cmds");
#endif
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(P.panel), TAG, "panel init");

    backlight_init();
    return ESP_OK;
}

/* the touch stretch (see tcal_axis): raw screen coordinates that land
 * on the screen's edges. Applied on the Tab5 (both panels; the v1 starts unstretched); read and set
 * through c_panel.touch_cal() everywhere, so the binding's QSTR exists
 * whatever the board (the QSTR scan does not see the board define). */
static int16_t tcal[4] = {0, TULIP_BOARD_TAB5 ? 40 : 0, SCREEN_W - 1, SCREEN_H - 1};

/* ---- GT911, minimal register reads (16-bit big-endian addressing) ---- */

static esp_err_t gt911_read(uint16_t reg, uint8_t *buf, size_t len)
{
    return reg16_read(P.touch, reg, buf, len);
}

static esp_err_t gt911_write0(uint16_t reg)
{
    uint8_t frame[3] = {(uint8_t)(reg >> 8), (uint8_t)reg, 0};
    return i2c_master_transmit(P.touch, frame, 3, 50);
}

static esp_err_t touch_init(void)
{
    ESP_RETURN_ON_ERROR(disp_i2c_init(), TAG, "i2c bus");

    /* surfer_port_init runs again on every soft reset: the handle from
     * the first boot is still on the bus, and re-adding it leaks one */
    if (P.touch)
        return ESP_OK;

#if TULIP_BOARD_TAB5
    /* An ST712x is touch and display on one die, at 0x55; display_init
     * has already said which Tab5 this is. Its report block is a fixed
     * number of slots (register 0x0009), read whole every poll. */
    if (P.tab5_rev == TAB5_V2_ST7121 || P.tab5_rev == TAB5_V2_ST7123) {
        i2c_device_config_t st_cfg = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = ST712X_ADDR,
            .scl_speed_hz = 400000,
        };
        i2c_master_dev_handle_t dev;
        ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(P.bus, &st_cfg, &dev),
                            TAG, "st712x dev");
        uint8_t slots = 0;
        if (reg16_read(dev, 0x0009, &slots, 1) != ESP_OK || slots == 0) {
            i2c_master_bus_rm_device(dev);
            ESP_LOGW(TAG, "ST712x touch not answering -- touch disabled");
            return ESP_ERR_NOT_FOUND;
        }
        P.touch = dev;
        P.touch_addr = ST712X_ADDR;
        P.touch_slots = slots > MAX_CONTACTS ? MAX_CONTACTS : slots;
        ESP_LOGI(TAG, "ST712x touch at 0x55, %u slots", slots);
        return ESP_OK;
    }
    if (P.tab5_rev != TAB5_V1_GT911)
        return ESP_ERR_NOT_FOUND;
    /* v1: a GT911, latched to 0x14 by the pull-up on its INT line when
     * tab5_panel_reset released it. That same pull-up then stops it
     * answering (M5's BSP: "there is resistor to 3V3 on interrupt pin
     * which is blocking GT911 touch"), so INT is held LOW as an output
     * from here on, which costs the interrupt -- touch is polled anyway.
     * The edge stretch is the ST7121's; this one starts unstretched. */
    {
        gpio_config_t ic = {
            .mode = GPIO_MODE_OUTPUT,
            .pull_up_en = GPIO_PULLUP_ENABLE,
            .pin_bit_mask = 1ULL << BOARD_TOUCH_INT,
        };
        gpio_config(&ic);
        gpio_set_level(BOARD_TOUCH_INT, 0);
        tcal[1] = 0;
    }
#endif

#ifdef BOARD_TOUCH_RST
    /* This board wires the GT911's RESET and INT to GPIOs, and the
     * address it answers at is latched from INT at the end of reset:
     * INT low gives 0x5D, the address tried first below. Then INT goes
     * back to being an input, which is the GT911's own to drive. */
    gpio_config_t tp = {
        .mode = GPIO_MODE_OUTPUT,
        .pin_bit_mask = (1ULL << BOARD_TOUCH_RST) | (1ULL << BOARD_TOUCH_INT),
    };
    gpio_config(&tp);
    gpio_set_level(BOARD_TOUCH_INT, 0);
    gpio_set_level(BOARD_TOUCH_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(BOARD_TOUCH_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_direction(BOARD_TOUCH_INT, GPIO_MODE_INPUT);
    vTaskDelay(pdMS_TO_TICKS(50));
#endif

    /* Found by a zero-length write on a device handle, NOT
     * i2c_master_probe -- which leaves the last read's cursor behind and
     * lets the completion ISR store through its stack; i2c_shell.c has
     * the story. */
#if TULIP_BOARD_TAB5
    const uint16_t addrs[] = {GT911_ADDR_ALT, GT911_ADDR};
#else
    const uint16_t addrs[] = {GT911_ADDR, GT911_ADDR_ALT};
#endif
    for (size_t i = 0; i < 2; i++) {
        i2c_device_config_t dev_cfg = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = addrs[i],
            .scl_speed_hz = 400000,
        };
        i2c_master_dev_handle_t dev;
        ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(P.bus, &dev_cfg, &dev),
                            TAG, "gt911 dev");
        if (shell_i2c_ping(dev, 100) == ESP_OK) {
            P.touch = dev;
            P.touch_addr = addrs[i];
            ESP_LOGI(TAG, "GT911 at 0x%02x", addrs[i]);
            return ESP_OK;
        }
        i2c_master_bus_rm_device(dev);
    }
    ESP_LOGW(TAG, "GT911 not found — touch disabled");
    return ESP_ERR_NOT_FOUND;
}

/* multitouch: Goodix track ids preserved so a UI can follow individual
 * fingers (surfer's touches() poll API). Each point record is 8 bytes at
 * 0x814F: id, x lo/hi, y lo/hi, size lo/hi, resv.
 *
 * TEN, NOT FIVE, AND THAT WAS A STACK SMASH WAITING FOR A PANEL. The
 * scratch buffer was sized 5*8 while surfer asks for 8 contacts
 * (modsurfer.c: surf_touch_points(pts, 8)) and the status register's low
 * nibble is a COUNT — unreachable on the 7"'s GT911, which tops out at
 * five, and reachable with a sixth finger on the 8.8"'s GT9271, which
 * does ten. Size the buffer to what the register can say, not to what
 * the panel we happened to have could produce. */

/* PANEL COORDINATES IN, SCREEN COORDINATES OUT — the inverse of whatever
 * the hal is doing to the picture, in one place, because a display and a
 * touchscreen that disagree about which way is up is the single most
 * confusing thing a machine can do.
 *
 * The hal rotates COUNTER-CLOCKWISE, so at 90 a screen point (sx, sy)
 * is drawn at panel (sy, SCREEN_W-1-sx) — invert that and a panel point
 * (px, py) is the screen point (SCREEN_W-1-py, px). */
static void touch_map(int16_t px, int16_t py, int16_t *x, int16_t *y)
{
    if (px < 0) px = 0;
    if (px >= LCD_W) px = LCD_W - 1;
    if (py < 0) py = 0;
    if (py >= LCD_H) py = LCD_H - 1;
#if TOUCH_FLIP
    px = (int16_t)(LCD_W - 1 - px);
    py = (int16_t)(LCD_H - 1 - py);
#endif
#if PANEL_ROT == 90
    *x = (int16_t)(SCREEN_W - 1 - py);
    *y = px;
#elif PANEL_ROT == 270
    *x = py;
    *y = (int16_t)(SCREEN_H - 1 - px);
#elif PANEL_ROT == 180
    *x = (int16_t)(SCREEN_W - 1 - px);
    *y = (int16_t)(SCREEN_H - 1 - py);
#else
    *x = px;
    *y = py;
#endif
}

#if TULIP_BOARD_TAB5
/* ST712x: register 0x0010's bit 3 says the report block holds
 * coordinates; each slot is 7 bytes at 0x0014 -- valid in bit 7 of the
 * first, 14-bit x and 16-bit y big-endian, then area and intensity
 * (espressif/esp_lcd_touch_st7123). The slot number is the track id:
 * the controller keeps a finger in its slot for as long as it is down. */
static void touch_map(int16_t px, int16_t py, int16_t *x, int16_t *y);

/* THE TOP EDGE READS 5 mm LOW, AND A LINEAR STRETCH IS THE FIX.
 * Measured 2026-12-18 on a v2 ST7121 Tab5, landscape, by a finger run
 * along each edge of the glass: left x 19, right 1279, bottom y 704 --
 * all at the edge -- and TOP y 60. A finger cannot get its centre
 * nearer the top than that (the bezel, or the sensor pulling the
 * centroid inward there), so a 44 px toolbar along the top of the
 * screen was all but unreachable: twelve taps on such buttons gave one
 * hit. Crosshairs gave the same picture -- (640,12) read y 53,
 * (640,360) read 380, (640,708) read 692.
 *
 * So reported screen coordinates are stretched linearly so that the
 * raw edge values land on the screen's edges: [left, right] onto
 * [0, W-1] and [top, bottom] onto [0, H-1]. Only y needs it by default.
 * The four numbers are SCREEN pixels as the controller reports them,
 * and c_panel.touch_cal() reads and sets them: a different panel batch
 * or a different hand is a call, not a rebuild. */
static int16_t tcal_axis(int16_t v, int16_t lo, int16_t hi, int16_t n)
{
    if (hi <= lo)
        return v;
    int32_t r = ((int32_t)(v - lo) * (n - 1) + (hi - lo) / 2) / (hi - lo);
    if (r < 0) r = 0;
    if (r > n - 1) r = n - 1;
    return (int16_t)r;
}

static int st712x_poll_multi(surf_touch_pt *out, int max)
{
    uint8_t adv = 0;
    if (gt911_read(0x0010, &adv, 1) != ESP_OK)
        return -1;
    if (!(adv & 0x08))
        return 0;
    uint8_t r[MAX_CONTACTS * 7];
    int n = P.touch_slots;
    if (gt911_read(0x0014, r, (size_t)n * 7) != ESP_OK)
        return -1;
    int wrote = 0;
    for (int i = 0; i < n && wrote < max; i++) {
        const uint8_t *e = r + i * 7;
        if (!(e[0] & 0x80))
            continue;
        int16_t px = (int16_t)(((e[0] & 0x3f) << 8) | e[1]);
        int16_t py = (int16_t)((e[2] << 8) | e[3]);
        int16_t sx, sy;
        touch_map(px, py, &sx, &sy);
        sx = tcal_axis(sx, tcal[0], tcal[2], SCREEN_W);
        sy = tcal_axis(sy, tcal[1], tcal[3], SCREEN_H);
        out[wrote++] = (surf_touch_pt){sx, sy, (uint8_t)i};
    }
    return wrote;
}
#endif

static int touch_poll_multi(surf_touch_pt *out, int max)
{
    if (!P.touch)
        return 0;
#if TULIP_BOARD_TAB5
    if (P.touch_slots)
        return st712x_poll_multi(out, max);
#endif
    uint8_t status = 0;
    if (gt911_read(GT911_REG_STATUS, &status, 1) != ESP_OK)
        return -1;                    /* i2c hiccup: keep previous state */
    if (!(status & 0x80))
        return -1;                    /* no fresh data yet */
    int n = status & 0x0f;
    if (n > max) n = max;
    if (n > MAX_CONTACTS) n = MAX_CONTACTS;
    int wrote = 0;
    if (n > 0) {
        uint8_t p[MAX_CONTACTS * 8];
        if (gt911_read(GT911_REG_TRACK, p, (uint16_t)(n * 8)) == ESP_OK) {
            for (int i = 0; i < n; i++) {
                const uint8_t *r = p + i * 8;
                int16_t rx = (int16_t)(r[1] | (r[2] << 8));
                int16_t ry = (int16_t)(r[3] | (r[4] << 8));
                int16_t sx, sy;
                touch_map(rx, ry, &sx, &sy);
#if TULIP_BOARD_TAB5
                sx = tcal_axis(sx, tcal[0], tcal[2], SCREEN_W);
                sy = tcal_axis(sy, tcal[1], tcal[3], SCREEN_H);
#endif
                out[wrote++] = (surf_touch_pt){sx, sy, r[0]};
            }
        }
    }
    gt911_write0(GT911_REG_STATUS);   /* ack */
    return wrote;
}

/* -1 from the raw poll means "no fresh report": GT911 only raises its
 * ready bit at its own scan rate, and treating that as "no fingers"
 * would synthesize touch-ups between reports. Hold the last state. */
static int touch_poll_multi_held(surf_touch_pt *out, int max)
{
    static surf_touch_pt last[MAX_CONTACTS];
    static int nlast;
    int n = touch_poll_multi(out, max);
    if (n < 0) {
        n = nlast < max ? nlast : max;
        for (int i = 0; i < n; i++)
            out[i] = last[i];
        return n;
    }
    nlast = n > MAX_CONTACTS ? MAX_CONTACTS : n;
    for (int i = 0; i < nlast; i++)
        last[i] = out[i];
    return n;
}

static bool touch_poll(int16_t *x, int16_t *y);

/* THE MOUSE IS TWO FINGERS. The USB driver holds a pointer in screen
 * pixels; here its left button is a contact at the pointer and its
 * right button a SECOND contact at the same spot -- ids 250 and 251,
 * above anything the GT911 tracks -- so a click is a tap, a drag is a
 * drag, and a right-click is a second finger down for whatever an app
 * makes of two. Merged into both of the hal's feeds: the single-pointer
 * poll (a panel finger wins) and the multitouch list (appended). */
#define MOUSE_ID_L 250
#define MOUSE_ID_R 251

static bool touch_poll_with_mouse(int16_t *x, int16_t *y)
{
    if (touch_poll(x, y))
        return true;
    int mx, my;
    uint8_t b;
    if (usb_input_mouse(&mx, &my, &b) && (b & 1)) {
        *x = (int16_t)mx;
        *y = (int16_t)my;
        return true;
    }
    return false;
}

static int touch_poll_multi_held(surf_touch_pt *out, int max);

static int touch_poll_multi_with_mouse(surf_touch_pt *out, int max)
{
    int n = touch_poll_multi_held(out, max);
    if (n < 0)
        n = 0;
    int mx, my;
    uint8_t b;
    if (usb_input_mouse(&mx, &my, &b)) {
        if ((b & 1) && n < max)
            out[n++] = (surf_touch_pt){(int16_t)mx, (int16_t)my, MOUSE_ID_L};
        if ((b & 2) && n < max)
            out[n++] = (surf_touch_pt){(int16_t)mx, (int16_t)my, MOUSE_ID_R};
    }
    return n;
}

static bool touch_poll(int16_t *x, int16_t *y)
{
    if (!P.touch)
        return false;
#if TULIP_BOARD_TAB5
    if (P.touch_slots) {
        surf_touch_pt pt;
        if (st712x_poll_multi(&pt, 1) != 1)
            return false;
        *x = pt.x;
        *y = pt.y;
        return true;
    }
#endif
    uint8_t status = 0;
    if (gt911_read(GT911_REG_STATUS, &status, 1) != ESP_OK)
        return false;
    if (!(status & 0x80))
        return false;  /* no fresh data */
    uint8_t n = status & 0x0f;
    bool down = false;
    if (n > 0) {
        uint8_t p[6];
        if (gt911_read(GT911_REG_POINT, p, sizeof p) == ESP_OK) {
            /* the panel is mounted 180° from the touch controller: the
             * BSP mirrors both axes (mirror_x = mirror_y = 1) and so
             * must we */
            int16_t rx = (int16_t)(p[0] | (p[1] << 8));
            int16_t ry = (int16_t)(p[2] | (p[3] << 8));
            touch_map(rx, ry, x, y);
            down = true;
        }
    }
    gt911_write0(GT911_REG_STATUS);  /* ack */
    return down;
}

/* ---- surfer_port ---- */

/* NO, AND IT CANNOT BE ASKED. surfer only re-shapes the display when
 * `surfer.init()` is called at a size the live one was not built at,
 * and this port's size is the PANEL — c_panel.size() reports it and
 * ui.py asks, so the answer is the same every boot and every soft
 * reset. A DSI panel's raster is fixed at bring-up; there is nothing
 * here that could honestly say yes. */
bool surfer_port_resize(int16_t w, int16_t h)
{
    (void)w;
    (void)h;
    return false;
}

const surf_hal *surfer_port_init(int16_t w, int16_t h, bool single_buffer)
{
    /* THE PANEL IS WHAT IT IS — but say so, because the caller's size is
     * not merely ignored: the binding hands ITS w/h to surf_init while
     * the framebuffer here is the panel's, so a disagreement makes
     * surfer compose w-wide rows into the panel's stride. 1024 into 480
     * writes 1088 bytes past the end of every row and off the end of the
     * buffer entirely near the bottom — which boots, banners, and then
     * dies seconds later in the Python heap with a corrupted object.
     * Cost an hour once; a printed line is the whole fix. */
    if (w != SCREEN_W || h != SCREEN_H)
        ESP_LOGE(TAG, "surfer.init(%d,%d) but the screen is %dx%d — "
                      "fix ui.W/ui.H or this WILL corrupt memory",
                 w, h, SCREEN_W, SCREEN_H);
    if (display_init() != ESP_OK)
        return NULL;
    touch_init();  /* soft-fail: keyboard-only still works */
    usb_input_init();   /* USB driver pushes into surfer's feed API */
    usb_input_mouse_bounds(SCREEN_W, SCREEN_H);   /* ...and its pointer stays on the screen */
    qwstpad_init();     /* ...so does the i2c gamepad, on the same API */
    minijoy_init();     /* ...and the i2c thumbstick, on the same bus */
    /* ...and the OTHER USB port, the High-Speed one, is a DEVICE: a
     * serial terminal, MIDI and a sound card for whatever plugs the
     * board into a computer. Its own PHY, its own controller, its own
     * task; USB=none at build time makes this a no-op. */
    usb_gadget_init();

    void *fb0 = NULL, *fb1 = NULL, *fb2 = NULL;
    if (esp_lcd_dpi_panel_get_frame_buffer(P.panel, 3, &fb0, &fb1, &fb2) != ESP_OK)
        return NULL;

    surf_hal_p4_cfg cfg = {
        .panel = P.panel,
        .scan_fbs = {fb0, fb1, fb2},
        .w = SCREEN_W,          /* LOGICAL, not the panel's raster: at 90
                                 * and 270 the hal turns it on the way out */
        .h = SCREEN_H,
        .rotation = PANEL_ROT,
        .touch_poll = touch_poll_with_mouse,
        .touch_poll_multi = touch_poll_multi_with_mouse,
        .single_buffer = single_buffer,
    };
    p4_hal = surf_hal_p4_init(&cfg);
    return p4_hal;
}

/* The hal surfer composes through, kept so the USB gadget's UVC camera
 * can read the compose buffer (hal->fb_ptr, the textgrid fast path's
 * door). port_p4 owns the panel, so it is the one that can answer
 * "where are the pixels and how wide is a row". */

const void *tulip_p4_fb(int32_t *stride_bytes, int *w, int *h)
{
    if (p4_hal == NULL || p4_hal->fb_ptr == NULL)
        return NULL;
    if (w) *w = SCREEN_W;
    if (h) *h = SCREEN_H;
    return p4_hal->fb_ptr(stride_bytes);
}

bool surfer_port_pump(void)
{
    /* Present never blocks (triple buffering), so pace the Python loop
     * here — a short sleep keeps FreeRTOS breathing without eating a
     * third of a 60fps frame budget. */
    vTaskDelay(pdMS_TO_TICKS(2));
    return true;
}

/* Input is not pulled through the port any more: the USB driver
 * (usb_input.c) pushes keys + pad state straight into surfer's feed
 * API from its own task. */

/* busy%% per core = 1 - idle-task runtime share, from the FreeRTOS
 * runtime counters (µs, esp_timer stats clock — sdkconfig.surfer turns
 * them on). Delta since the previous call; first call averages since
 * boot. */
int surfer_port_cpu_usage(float *pct, int max)
{
    static uint32_t last_idle[2];
    static int64_t  last_t;
    int64_t now = esp_timer_get_time();
    int n = max < 2 ? max : 2;
    for (int i = 0; i < n; i++) {
        uint32_t idle = ulTaskGetIdleRunTimeCounterForCore(i);
        int64_t dt = now - last_t;
        uint32_t di = idle - last_idle[i];
        float busy = dt > 0 ? 100.0f * (1.0f - (float)di / (float)dt) : 0.0f;
        if (busy < 0.0f) busy = 0.0f;
        if (busy > 100.0f) busy = 100.0f;
        pct[i] = busy;
        last_idle[i] = idle;
    }
    last_t = now;
    return n;
}

bool surfer_port_screenshot(const char *path)
{
    /* No C-side path: MicroPython's VFS is not IDF's. Use
     * surfer.fb_read() from Python and write with Python file IO. */
    (void)path;
    return false;
}

void surfer_port_fb_sync_for_read(void)
{
    surf_hal_p4_fb_invalidate();
}

bool surfer_port_has_touch(void)
{
    return P.touch != NULL;
}

/* diagnostic: the GT911's configured output range (regs 0x8048..0x804B) */
bool surfer_port_touch_info(int *x_max, int *y_max)
{
    if (!P.touch)
        return false;
    uint8_t v[4];
    if (gt911_read(0x8048, v, 4) != ESP_OK)
        return false;
    *x_max = v[0] | (v[1] << 8);
    *y_max = v[2] | (v[3] << 8);
    return true;
}

void surfer_port_prepare_image(surf_image *img)
{
    /* flash .rodata → PSRAM: the PPA cannot DMA from memory-mapped flash */
    size_t bytes = (size_t)img->stride * img->h;
    size_t sz = (bytes + 127) & ~(size_t)127;
    void *px = heap_caps_aligned_alloc(128, sz, MALLOC_CAP_SPIRAM);
    if (!px) {
        ESP_LOGE(TAG, "asset PSRAM alloc failed (%u bytes)", (unsigned)bytes);
        return;
    }
    memcpy(px, img->pixels, bytes);
    esp_cache_msync(px, sz, ESP_CACHE_MSYNC_FLAG_DIR_C2M);
    img->pixels = px;
}


/* ---- c_panel: the display's own knobs, from Python ------------------
 *
 * A MODULE OF OUR OWN rather than a hook in surfer, and the boundary
 * rule is what decides it: surfer is a UI library and has no notion of a
 * backlight, while the pin this drives is a fact about THIS board — and
 * a jumpered one at that (GPIO 4, not the stock 26, because 26/27 are
 * the FS-USB PHY the keyboard needs). Hardware is tulip2's side of the
 * line.
 *
 *   c_panel.brightness()      -> 0.0 .. 1.0
 *   c_panel.brightness(0.4)   -> sets it, returns what was actually set
 *   c_panel.pwm()             -> False if ledc refused and it is on/off
 */
static mp_obj_t c_panel_brightness(size_t n_args, const mp_obj_t *args)
{
    if (n_args == 0)
        return mp_obj_new_float(surfer_p4_backlight_get());
    return mp_obj_new_float(
        surfer_p4_backlight((float)mp_obj_get_float(args[0])));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_panel_brightness_obj, 0, 1,
                                           c_panel_brightness);

static mp_obj_t c_panel_pwm(void) { return mp_obj_new_bool(bl_pwm); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_pwm_obj, c_panel_pwm);

/* c_panel.size() -> (w, h), THE SCREEN and not the panel's own raster:
 * what surfer composes and what ui.W/ui.H must be.
 *
 * It is published because the alternative is Python writing the number
 * down, and Python is on four targets while the panel is on one. A
 * `W, H = 1920, 480` in ui.py is right for the board and wrong for the
 * desktop, the browser and the phone the same file serves — and getting
 * it wrong is not a layout bug here, it is the heap smash the guard in
 * surfer_port_init exists to shout about. So the machine that KNOWS
 * answers, and everyone else keeps the default. */
/* c_panel.touch_cal()                  -> (left, top, right, bottom)
 * c_panel.touch_cal((l, t, r, b))      -> sets them, returns the new four
 * The raw screen coordinates that should land on the screen's edges;
 * (0, 0, W-1, H-1) is no correction, and is the default everywhere
 * but the Tab5, the one board that applies it. See tcal_axis. */
static mp_obj_t c_panel_touch_cal(size_t n_args, const mp_obj_t *args)
{
    if (n_args) {
        size_t n;
        mp_obj_t *v;
        mp_obj_get_array(args[0], &n, &v);
        if (n != 4)
            mp_raise_ValueError(MP_ERROR_TEXT("touch_cal wants (left, top, right, bottom)"));
        int16_t c[4];
        for (int i = 0; i < 4; i++)
            c[i] = (int16_t)mp_obj_get_int(v[i]);
        if (c[2] <= c[0] || c[3] <= c[1])
            mp_raise_ValueError(MP_ERROR_TEXT("touch_cal: right/bottom must exceed left/top"));
        for (int i = 0; i < 4; i++)
            tcal[i] = c[i];
    }
    mp_obj_t t[4];
    for (int i = 0; i < 4; i++)
        t[i] = MP_OBJ_NEW_SMALL_INT(tcal[i]);
    return mp_obj_new_tuple(4, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_panel_touch_cal_obj, 0, 1,
                                           c_panel_touch_cal);

/* c_panel.charge()        -> True/False, or None on a board without one
 * c_panel.charge(on)      -> sets it, returns what it is now
 * The Tab5's battery charger. See the Tab5 section of CLAUDE.md for why
 * the machine switches it itself. */
static mp_obj_t c_panel_charge(size_t n_args, const mp_obj_t *args)
{
    if (n_args && tab5_charge(mp_obj_is_true(args[0])) != ESP_OK)
        return mp_const_none;
    if (!TULIP_BOARD_TAB5)
        return mp_const_none;
    return mp_obj_new_bool(tab5_charge_get());
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_panel_charge_obj, 0, 1,
                                           c_panel_charge);

/* c_panel.power() -> (vbat_mv, shunt_uv, (exp43_out, exp43_in,
 * exp44_out, exp44_in)), or None on a board without them. What to read
 * when the USB-A port or the keyboard connector goes dark: whether the
 * 5V enables are set, and what the pack has left.
 * c_panel.power(usb=bool) switches USB-A's 5V first. */
static mp_obj_t c_panel_power(size_t n_args, const mp_obj_t *args, mp_map_t *kw)
{
    (void)n_args; (void)args;
    if (!TULIP_BOARD_TAB5)
        return mp_const_none;
    mp_map_elem_t *u = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_usb), MP_MAP_LOOKUP);
    if (u)
        tab5_usb_vbus(mp_obj_is_true(u->value));
    int mv, uv, regs[4];
    if (tab5_power(&mv, &uv, regs) != ESP_OK)
        return mp_const_none;
    mp_obj_t r[4];
    for (int i = 0; i < 4; i++)
        r[i] = MP_OBJ_NEW_SMALL_INT(regs[i]);
    mp_obj_t t[3] = {MP_OBJ_NEW_SMALL_INT(mv), MP_OBJ_NEW_SMALL_INT(uv),
                     mp_obj_new_tuple(4, r)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(c_panel_power_obj, 0, c_panel_power);

/* c_panel.camera()        -> the camera's chip ID (0xEB52 for the SC2356),
 *                            powering and clocking it first
 * c_panel.camera(img)     -> copies the newest frame into an RGB565
 *                            surfer Image, scaled to fill it (the camera
 *                            is 1280x720), waiting up to a second for one
 *                            not handed out before; returns its frame
 *                            number. flush and damage are the caller's
 * c_panel.camera(img, wait=False) -> the same, or None at once when no
 *                            new frame has finished: for an app's frame()
 * c_panel.camera(start=True) -> starts capturing, returns None
 * c_panel.camera(jpeg=q)  -> the next frame at full size as JPEG bytes,
 *                            quality q (1..100), by the hardware encoder
 * c_panel.camera(False)   -> stops it and switches it off, returns None
 * c_panel.camera(reg=a)   -> one register's value
 * c_panel.camera(reg=a, val=v) -> writes one register, returns None
 * c_panel.camera(auto=b)  -> the exposure / white-balance loop on or off
 * c_panel.camera(black=n) -> the black level the ISP subtracts (RAW8)
 * c_panel.camera(state=True) -> (lines, gain/128, r_gain/1000,
 *                            b_gain/1000, mean luma, auto)
 * c_panel.camera(stats=True) -> (us the last read's copy took, reads)
 * None on a board without one; raises OSError when it does not answer. */
static mp_obj_t c_panel_camera(size_t n_args, const mp_obj_t *args, mp_map_t *kw)
{
    if (!TULIP_BOARD_TAB5)
        return mp_const_none;
    if (n_args && !mp_obj_is_true(args[0])) {
        tab5_cam_stop();
        return mp_const_none;
    }
    if (n_args && args[0] != mp_const_true) {
        mp_buffer_info_t buf;
        mp_get_buffer_raise(args[0], &buf, MP_BUFFER_WRITE);
        if (mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_format)) != SURF_FMT_RGB565)
            mp_raise_ValueError(MP_ERROR_TEXT("camera wants an RGB565 image"));
        int w = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_w));
        int h = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_h));
        int stride = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_stride));
        if ((size_t)stride * h > buf.len || w * 2 > stride)
            mp_raise_ValueError(MP_ERROR_TEXT("image buffer too small"));
        mp_map_elem_t *wt = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_wait), MP_MAP_LOOKUP);
        int timeout = wt && !mp_obj_is_true(wt->value) ? 0 : 1000;
        uint32_t frames = 0;
        esp_err_t err;
        MP_THREAD_GIL_EXIT();
        err = tab5_cam_grab((uint16_t *)buf.buf, w, h, stride, timeout, &frames);
        MP_THREAD_GIL_ENTER();
        if (err == ESP_ERR_NOT_FOUND)
            return mp_const_none;        /* nothing new yet: wait=False */
        if (err != ESP_OK) {
            const char *why = tab5_cam_why();
            mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("camera: %s: %s\n%s"),
                              why ? why : "grab", esp_err_to_name(err),
                              tab5_cam_log());
        }
        return mp_obj_new_int_from_uint(frames);
    }
    if (mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_start), MP_MAP_LOOKUP)) {
        esp_err_t e = tab5_cam_start();
        if (e != ESP_OK) {
            const char *why = tab5_cam_why();
            mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("camera: %s: %s\n%s"),
                              why ? why : "start", esp_err_to_name(e),
                              tab5_cam_log());
        }
        return mp_const_none;
    }
    mp_map_elem_t *jq = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_jpeg), MP_MAP_LOOKUP);
    if (jq) {
        uint8_t *jb = NULL;
        size_t jn = 0;
        int q = mp_obj_get_int(jq->value);
        esp_err_t e;
        MP_THREAD_GIL_EXIT();
        e = tab5_cam_jpeg(q, &jb, &jn);
        MP_THREAD_GIL_ENTER();
        if (e != ESP_OK)
            mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("camera: jpeg: %s"),
                              esp_err_to_name(e));
        mp_obj_t b = mp_obj_new_bytes(jb, jn);
        heap_caps_free(jb);
        return b;
    }
    mp_map_elem_t *au = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_auto), MP_MAP_LOOKUP);
    if (au) {
        tab5_cam_auto(mp_obj_is_true(au->value));
        return mp_const_none;
    }
    mp_map_elem_t *bl = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_black), MP_MAP_LOOKUP);
    if (bl) {
        esp_err_t e = tab5_cam_black(mp_obj_get_int(bl->value));
        if (e != ESP_OK)
            mp_raise_OSError(e);
        return mp_const_none;
    }
    if (mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_stats), MP_MAP_LOOKUP)) {
        uint32_t us, reads;
        tab5_cam_stats(&us, &reads);
        mp_obj_t t[2] = {mp_obj_new_int_from_uint(us), mp_obj_new_int_from_uint(reads)};
        return mp_obj_new_tuple(2, t);
    }
    if (mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_state), MP_MAP_LOOKUP)) {
        int v[5];
        bool on;
        tab5_cam_state(&v[0], &v[1], &v[2], &v[3], &v[4], &on);
        mp_obj_t t[6];
        for (int i = 0; i < 5; i++)
            t[i] = MP_OBJ_NEW_SMALL_INT(v[i]);
        t[5] = mp_obj_new_bool(on);
        return mp_obj_new_tuple(6, t);
    }
    mp_map_elem_t *r = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_reg), MP_MAP_LOOKUP);
    esp_err_t err;
    if (r) {
        mp_map_elem_t *wv = mp_map_lookup(kw, MP_OBJ_NEW_QSTR(MP_QSTR_val), MP_MAP_LOOKUP);
        uint16_t reg = (uint16_t)mp_obj_get_int(r->value);
        uint8_t v = 0;
        err = tab5_cam_power(true);
        if (err == ESP_OK)
            err = wv ? tab5_cam_write(reg, (uint8_t)mp_obj_get_int(wv->value))
                     : tab5_cam_read(reg, &v);
        if (err != ESP_OK)
            mp_raise_OSError(err);
        return wv ? mp_const_none : MP_OBJ_NEW_SMALL_INT(v);
    }
    int pid;
    err = tab5_cam_probe(&pid);
    if (err != ESP_OK)
        mp_raise_OSError(err);
    return MP_OBJ_NEW_SMALL_INT(pid);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(c_panel_camera_obj, 0, c_panel_camera);

/* c_panel.keyboard() -> (docked, events, errors, drops, ((mod, usage), ...))
 * The Tab5's docked keyboard, and the last events it sent as read --
 * what to look at when a key types the wrong thing. (False, 0, 0, 0, ())
 * on every other board. */
static mp_obj_t c_panel_keyboard(void)
{
    uint32_t ev, er, dr;
    tab5_kbd_stats(&ev, &er, &dr);
    uint8_t pairs[32];
    int n = tab5_kbd_recent(pairs, 16);
    mp_obj_t items[16];
    for (int i = 0; i < n; i++) {
        mp_obj_t t[2] = {MP_OBJ_NEW_SMALL_INT(pairs[2 * i]),
                         MP_OBJ_NEW_SMALL_INT(pairs[2 * i + 1])};
        items[i] = mp_obj_new_tuple(2, t);
    }
    mp_obj_t r[5] = {mp_obj_new_bool(tab5_kbd_connected()),
                     mp_obj_new_int_from_uint(ev), mp_obj_new_int_from_uint(er),
                     mp_obj_new_int_from_uint(dr), mp_obj_new_tuple((size_t)n, items)};
    return mp_obj_new_tuple(5, r);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_keyboard_obj, c_panel_keyboard);

static mp_obj_t c_panel_size(void)
{
#ifdef PANEL_DPI
    /* (w, h, dpi): ui.py takes the third element as the panel's density
     * when it is there, and the 7"'s 169 when it is not */
    mp_obj_t t[3] = {MP_OBJ_NEW_SMALL_INT(SCREEN_W),
                     MP_OBJ_NEW_SMALL_INT(SCREEN_H),
                     MP_OBJ_NEW_SMALL_INT(PANEL_DPI)};
    return mp_obj_new_tuple(3, t);
#else
    mp_obj_t t[2] = {MP_OBJ_NEW_SMALL_INT(SCREEN_W),
                     MP_OBJ_NEW_SMALL_INT(SCREEN_H)};
    return mp_obj_new_tuple(2, t);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_size_obj, c_panel_size);

/* c_panel.touch() -> the touch controller's i2c address on the panel's
 * own bus (controller 1, the one c_amy.i2c_scan cannot see), or None
 * when none answered at boot. Settings' Devices tab lists it. */
static mp_obj_t c_panel_touch(void)
{
    return P.touch_addr ? MP_OBJ_NEW_SMALL_INT(P.touch_addr) : mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_touch_obj, c_panel_touch);

/* c_panel.battery() -> (battery_mv, percent, charge, led, adc_mv), or
 * None when there is no reading: off the Elecrow, before the first
 * read has landed, or when the STC8 has not answered sensibly for
 * thirty seconds (three missed checks).
 *
 * The STC8H1K08 power MCU on the shared bus, 0x2F. The register map is
 * the board's own STC8 FIRMWARE, not the chip's (Elecrow's reference,
 * 2026-12-14): write 0x00, read 11 bytes --
 *   0..3  ADC pin, mV, uint32 LE      4..7  battery, mV, uint32 LE
 *   8     percent (3500..4200 mV, linear: a voltage guess, not a gauge)
 *   9     0 idle, 1 charging, 2 full, 3 not charging, 4 charge fault
 *   10    LED mode: 0 off, 1 red, 2 green, 3 off, 4 red blinking
 *
 * READ BY A TASK OF ITS OWN, ONCE EVERY TEN SECONDS, and the call
 * answers from what it cached: the task bar asks from the frame, and
 * the STC8 shares the I2C bus with the CV chips, so every read is bus
 * time the CV jacks wait for. The STC8 averages over ~3 s and a charge
 * moves over minutes; the cost of ten seconds is a charging bolt that
 * can lag a plug or an unplug by that much. The task is pinned to SHELL_I2C_CORE, where a read
 * is a plain transaction (i2c_shell.h), and is made on the first call
 * so nothing touches 0x2F on a machine that never asks.
 *
 * MEASURED 2026-12-14: 23 reads in 40 came back with bytes 4..10 all
 * ZERO while the ADC bytes were right -- the STC8 rewriting its buffer
 * under the read, by the look of it -- and 2 failed. A zero battery is
 * not a battery, so it is retried like a failed read -- three tries,
 * 4 ms apart, at most ~30 ms of a bad check; a check that misses all
 * three keeps the last reading. Everything is range-checked before it is
 * believed: their reference I2C ISR increments the address twice when
 * sending, so a sequential read may come back shifted, and a shifted
 * read must not reach a battery icon as a number. */
#if TULIP_BOARD_ELECROW_V1
static i2c_master_dev_handle_t stc8_dev;
static portMUX_TYPE stc8_mux = portMUX_INITIALIZER_UNLOCKED;
static struct {
    uint32_t mv, adc;
    uint8_t pct, st, led;
    bool valid;
    int64_t at_us;
} stc8_last;
static bool stc8_started;

static bool stc8_read_once(void)
{
    uint8_t reg = 0x00, d[11];
    for (int tries = 0; tries < 3; tries++) {
        if (tries) vTaskDelay(pdMS_TO_TICKS(4));
        /* 10 ms: the read is ~1.3 ms at 100 kHz, and a wait longer
         * than the CV ADC's own 10 ms holds the shared bus past it */
        if (shell_i2c_read(stc8_dev, &reg, 1, d, sizeof d, 10) != ESP_OK)
            continue;
        uint32_t adc = d[0] | d[1] << 8 | d[2] << 16 | (uint32_t)d[3] << 24;
        uint32_t mv = d[4] | d[5] << 8 | d[6] << 16 | (uint32_t)d[7] << 24;
        if (mv < 2500 || mv > 6000 || d[8] > 100 || d[9] > 4 || d[10] > 4)
            continue;
        portENTER_CRITICAL(&stc8_mux);
        stc8_last.mv = mv;
        stc8_last.adc = adc;
        stc8_last.pct = d[8];
        stc8_last.st = d[9];
        stc8_last.led = d[10];
        stc8_last.valid = true;
        stc8_last.at_us = esp_timer_get_time();
        portEXIT_CRITICAL(&stc8_mux);
        return true;
    }
    return false;
}

static void stc8_task(void *arg)
{
    (void)arg;
    for (;;) {
        stc8_read_once();
        vTaskDelay(pdMS_TO_TICKS(10000));
    }
}
#endif

/* Defined on every board, None off the Elecrow: the QSTR scan does not
 * see TULIP_BOARD_ELECROW_V1, so a table entry behind it fails the
 * build. */
static mp_obj_t c_panel_battery(void)
{
#if !TULIP_BOARD_ELECROW_V1
    return mp_const_none;
#else
    if (!stc8_started) {
        stc8_started = true;
        i2c_master_bus_handle_t bus;
        if (shell_i2c_bus(&bus) != ESP_OK) return mp_const_none;
        i2c_device_config_t dc = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = 0x2F,
            .scl_speed_hz = 100000,
        };
        if (i2c_master_bus_add_device(bus, &dc, &stc8_dev) != ESP_OK)
            return mp_const_none;
        xTaskCreatePinnedToCore(stc8_task, "stc8", 3072, NULL, 3, NULL,
                                SHELL_I2C_CORE);
    }
    portENTER_CRITICAL(&stc8_mux);
    typeof(stc8_last) b = stc8_last;
    portEXIT_CRITICAL(&stc8_mux);
    if (!b.valid || esp_timer_get_time() - b.at_us > 30000000)
        return mp_const_none;
    mp_obj_t t[5] = {
        mp_obj_new_int_from_uint(b.mv), MP_OBJ_NEW_SMALL_INT(b.pct),
        MP_OBJ_NEW_SMALL_INT(b.st), MP_OBJ_NEW_SMALL_INT(b.led),
        mp_obj_new_int_from_uint(b.adc),
    };
    return mp_obj_new_tuple(5, t);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_battery_obj, c_panel_battery);

/* c_panel.mouse() -> (x, y, buttons) while a USB mouse is on the host
 * port, None otherwise. tulip.py draws the pointer from it. */
static mp_obj_t c_panel_mouse(void)
{
    int x, y;
    uint8_t b;
    if (!usb_input_mouse(&x, &y, &b))
        return mp_const_none;
    mp_obj_t t[3] = {MP_OBJ_NEW_SMALL_INT(x), MP_OBJ_NEW_SMALL_INT(y), MP_OBJ_NEW_SMALL_INT(b)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_mouse_obj, c_panel_mouse);

/* c_panel.mouse_feed(dx, dy, buttons, wheel=0): a mouse report from
 * somewhere other than the USB host port -- python/bt.py's Bluetooth
 * mouse -- moving the same pointer the USB one does. mouse_present(on)
 * counts one in or out, so c_panel.mouse() and the touch merge answer
 * while it is connected. */
static mp_obj_t c_panel_mouse_feed(size_t n_args, const mp_obj_t *args)
{
    usb_input_mouse_move(mp_obj_get_int(args[0]), mp_obj_get_int(args[1]),
                         (uint8_t)mp_obj_get_int(args[2]),
                         n_args > 3 ? mp_obj_get_int(args[3]) : 0);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_panel_mouse_feed_obj, 3, 4, c_panel_mouse_feed);

#if CONFIG_BT_NIMBLE_ENABLED
/* A BLUETOOTH MOUSE'S POINTER REPORTS, DECODED IN C ON NIMBLE'S OWN TASK.
 *
 * bt.py does the pairing and the GATT setup, and could feed the pointer
 * from its IRQ -- but that IRQ is Python, so it needs the GIL, and the
 * host loop holds the GIL through all of surfer.tick() (the compose AND
 * the vsync wait). Measured on the P4X, 2026-10-06: every report waited
 * for the frame to end and they arrived in clumps 16-19 ms apart, the
 * pointer visibly trailing the hand. NimBLE calls a registered GAP
 * listener for every notification BEFORE it hands the event to
 * MicroPython, on its own task and with no GIL involved, so the pointer
 * report is decoded here and goes straight to usb_input_mouse_move.
 *
 * AND THE EVENT IS THEN KEPT FROM PYTHON, which is the half that
 * mattered. NimBLE calls the listener and then MicroPython's callback
 * on the SAME task, one after the other -- and that callback takes the
 * GIL to run the Python IRQ. So with the event passed on, the C path
 * moved the pointer at once and the radio task then sat waiting out
 * the frame before it could take the NEXT report: arrivals were still
 * frame-paced, and it read as "better, then worse again". The listener
 * gets the same struct the connection callback is called with, and
 * NimBLE frees the buffer from it afterwards whatever its type, so a
 * consumed pointer report is RELABELLED as an event MicroPython has no
 * case for (BLE_GAP_EVENT_DATA_LEN_CHG): its callback returns without
 * the GIL, and the task goes straight on. bt.log() therefore no longer
 * sees the pointer report; c_panel.ble_mouse() counts them.
 *
 * The decode is _decode_mouse's, by report length: the Report Map that
 * would give the field widths is cut off at 22 bytes on a minimum-MTU
 * link, so bt.py tells C which connection and attribute is the pointer
 * report and the shape tells the layout. */
#include "host/ble_gap.h"
#include "os/os_mbuf.h"

static struct ble_gap_event_listener ble_mouse_listener;
static bool ble_mouse_registered;
static volatile int ble_mouse_conn = -1;
static volatile int ble_mouse_attr = -1;
static volatile uint32_t ble_mouse_reports;

static int s12(int v) { return (v & 0x800) ? v - 0x1000 : v; }

static int ble_mouse_event(struct ble_gap_event *ev, void *arg)
{
    (void)arg;
    if (ev->type == BLE_GAP_EVENT_DISCONNECT) {
        if (ev->disconnect.conn.conn_handle == ble_mouse_conn) {
            ble_mouse_conn = -1;
            usb_input_mouse_move(0, 0, 0, 0);     /* nothing left pressed */
        }
        return 0;
    }
    if (ev->type != BLE_GAP_EVENT_NOTIFY_RX ||
        ev->notify_rx.conn_handle != ble_mouse_conn ||
        ev->notify_rx.attr_handle != ble_mouse_attr || ev->notify_rx.om == NULL)
        return 0;
    uint8_t d[16];
    int n = OS_MBUF_PKTLEN(ev->notify_rx.om);
    if (n > (int)sizeof d)
        n = sizeof d;
    if (n < 3 || os_mbuf_copydata(ev->notify_rx.om, 0, n, d) != 0)
        return 0;
    int dx, dy, wheel = 0;
    uint8_t b = d[0];
    if (n <= 5) {
        dx = (int8_t)d[1];
        dy = (int8_t)d[2];
        wheel = n > 3 ? (int8_t)d[3] : 0;
    } else if (n == 6) {
        dx = s12(d[1] | ((d[2] & 0x0F) << 8));
        dy = s12((d[2] >> 4) | (d[3] << 4));
        wheel = (int8_t)d[4];
    } else {
        dx = (int16_t)(d[1] | (d[2] << 8));
        dy = (int16_t)(d[3] | (d[4] << 8));
        wheel = n >= 9 ? (int16_t)(d[5] | (d[6] << 8)) : (int8_t)d[5];
    }
    usb_input_mouse_move(dx, dy, b, wheel);
    ble_mouse_reports++;
    ev->type = BLE_GAP_EVENT_DATA_LEN_CHG;   /* consumed: Python never waits on it */
    return 0;
}

/* c_panel.ble_mouse(conn_handle, attr_handle) arms it for that pointer
 * report; c_panel.ble_mouse(None) disarms. -> reports decoded so far,
 * or None on a build where the listener could not be registered. */
static mp_obj_t c_panel_ble_mouse(size_t n_args, const mp_obj_t *args)
{
    if (!ble_mouse_registered) {
        if (ble_gap_event_listener_register(&ble_mouse_listener, ble_mouse_event, NULL) != 0)
            return mp_const_none;
        ble_mouse_registered = true;
    }
    if (n_args >= 1) {
        if (args[0] == mp_const_none) {
            ble_mouse_conn = -1;
        } else if (n_args >= 2) {
            ble_mouse_attr = mp_obj_get_int(args[1]);
            ble_mouse_conn = mp_obj_get_int(args[0]);
        }
    }
    return mp_obj_new_int_from_uint(ble_mouse_reports);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_panel_ble_mouse_obj, 0, 2, c_panel_ble_mouse);
#endif

static mp_obj_t c_panel_mouse_present(mp_obj_t on)
{
    usb_input_mouse_present(mp_obj_is_true(on));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_panel_mouse_present_obj, c_panel_mouse_present);

/* The dimmest level that still LIGHTS. Published rather than duplicated
 * in Python, because a slider that runs 0..1 against a floor of 0.2
 * spends its bottom fifth doing nothing — a dead zone reads as a broken
 * control. The caller maps its travel onto [floor, 1] instead. */
static mp_obj_t c_panel_floor(void) { return mp_obj_new_float(BL_FLOOR); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_floor_obj, c_panel_floor);

/* c_panel.ppa() -> (timeouts, errors, skipped, dead, fbcpy_timeouts,
 * fbcpy_dead) — surfer's own 2D-engine health counters (hal_p4.h). All
 * zero / False on a healthy machine; `dead` latched means the PPA took
 * a wedge and the picture is frozen while the VM runs on. Published so
 * a frozen screen can be told apart from a dead machine FROM SERIAL,
 * which is the whole way this board is debugged. */
static mp_obj_t c_panel_ppa(void)
{
    /* ...then (late, late_max_ms): ops that timed out and FINISHED
     * afterwards, which is a slow interrupt and not a hung engine; then
     * sw_blends, the small blends the CPU drew instead */
    mp_obj_t t[9] = {
        mp_obj_new_int_from_uint(surf_hal_p4_ppa_timeouts),
        mp_obj_new_int_from_uint(surf_hal_p4_ppa_errors),
        mp_obj_new_int_from_uint(surf_hal_p4_ppa_skipped),
        mp_obj_new_bool(surf_hal_p4_ppa_dead),
        mp_obj_new_int_from_uint(surf_hal_p4_fbcpy_timeouts),
        mp_obj_new_bool(surf_hal_p4_fbcpy_dead),
        mp_obj_new_int_from_uint(surf_hal_p4_ppa_late),
        mp_obj_new_int_from_uint(surf_hal_p4_ppa_late_max_ms),
        mp_obj_new_int_from_uint(surf_hal_p4_sw_blends),
    };
    return mp_obj_new_tuple(9, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_ppa_obj, c_panel_ppa);

/* c_panel.tasks() -> [(name, core, priority, runtime_us, state), ...]
 * for every FreeRTOS task, from uxTaskGetSystemState. The runtime is
 * the counter surfer.cpu() derives its idle share from, per task: read
 * it twice round a window and the task whose share grew is the one
 * that was holding a core. Written to find what holds core 0 off the
 * USB task for milliseconds under parallax (2026-09-15); nothing else
 * on this machine can name a task. Core -1 is unpinned. */
static mp_obj_t c_panel_tasks(void)
{
    UBaseType_t n = uxTaskGetNumberOfTasks() + 4;
    TaskStatus_t *st = malloc(n * sizeof(TaskStatus_t));
    if (!st)
        return mp_const_none;
    uint32_t total = 0;
    n = uxTaskGetSystemState(st, n, &total);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    for (UBaseType_t i = 0; i < n; i++) {
        BaseType_t core = xTaskGetCoreID(st[i].xHandle);
        mp_obj_t t[5] = {
            mp_obj_new_str(st[i].pcTaskName, strlen(st[i].pcTaskName)),
            MP_OBJ_NEW_SMALL_INT(core == tskNO_AFFINITY ? -1 : core),
            MP_OBJ_NEW_SMALL_INT(st[i].uxCurrentPriority),
            mp_obj_new_int_from_uint(st[i].ulRunTimeCounter),
            MP_OBJ_NEW_SMALL_INT(st[i].eCurrentState),
        };
        mp_obj_list_append(list, mp_obj_new_tuple(5, t));
    }
    free(st);
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_tasks_obj, c_panel_tasks);

/* c_panel.ppa_wedge() -> 14-tuple: the op that wedged the engine
 * (surfer's snapshot; all zero until a timeout fires). Layout is
 * hal_p4.c's op_note comment. c_panel.ppa_last() is the same for the
 * most recent op submitted, wedge or not. */
static mp_obj_t ppa_arr(const uint32_t *a)
{
    mp_obj_t t[14];
    for (int i = 0; i < 14; i++)
        t[i] = mp_obj_new_int_from_uint(a[i]);
    return mp_obj_new_tuple(14, t);
}
static mp_obj_t c_panel_ppa_wedge(void)
{
    return ppa_arr(surf_hal_p4_wedge_op);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_ppa_wedge_obj, c_panel_ppa_wedge);
static mp_obj_t c_panel_ppa_lastop(void)
{
    return ppa_arr(surf_hal_p4_last_op);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_panel_ppa_lastop_obj, c_panel_ppa_lastop);

static const mp_rom_map_elem_t c_panel_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_panel)},
    {MP_ROM_QSTR(MP_QSTR_brightness), MP_ROM_PTR(&c_panel_brightness_obj)},
    {MP_ROM_QSTR(MP_QSTR_touch_cal), MP_ROM_PTR(&c_panel_touch_cal_obj)},
    {MP_ROM_QSTR(MP_QSTR_charge), MP_ROM_PTR(&c_panel_charge_obj)},
    {MP_ROM_QSTR(MP_QSTR_power), MP_ROM_PTR(&c_panel_power_obj)},
    {MP_ROM_QSTR(MP_QSTR_camera), MP_ROM_PTR(&c_panel_camera_obj)},
    {MP_ROM_QSTR(MP_QSTR_keyboard), MP_ROM_PTR(&c_panel_keyboard_obj)},
    {MP_ROM_QSTR(MP_QSTR_pwm), MP_ROM_PTR(&c_panel_pwm_obj)},
    {MP_ROM_QSTR(MP_QSTR_size), MP_ROM_PTR(&c_panel_size_obj)},
    {MP_ROM_QSTR(MP_QSTR_touch), MP_ROM_PTR(&c_panel_touch_obj)},
    {MP_ROM_QSTR(MP_QSTR_mouse), MP_ROM_PTR(&c_panel_mouse_obj)},
    {MP_ROM_QSTR(MP_QSTR_battery), MP_ROM_PTR(&c_panel_battery_obj)},
    {MP_ROM_QSTR(MP_QSTR_mouse_feed), MP_ROM_PTR(&c_panel_mouse_feed_obj)},
    {MP_ROM_QSTR(MP_QSTR_mouse_present), MP_ROM_PTR(&c_panel_mouse_present_obj)},
#if CONFIG_BT_NIMBLE_ENABLED
    {MP_ROM_QSTR(MP_QSTR_ble_mouse), MP_ROM_PTR(&c_panel_ble_mouse_obj)},
#endif
    {MP_ROM_QSTR(MP_QSTR_floor), MP_ROM_PTR(&c_panel_floor_obj)},
    {MP_ROM_QSTR(MP_QSTR_ppa), MP_ROM_PTR(&c_panel_ppa_obj)},
    {MP_ROM_QSTR(MP_QSTR_tasks), MP_ROM_PTR(&c_panel_tasks_obj)},
    {MP_ROM_QSTR(MP_QSTR_ppa_wedge), MP_ROM_PTR(&c_panel_ppa_wedge_obj)},
    {MP_ROM_QSTR(MP_QSTR_ppa_last), MP_ROM_PTR(&c_panel_ppa_lastop_obj)},
};
static MP_DEFINE_CONST_DICT(c_panel_module_globals, c_panel_globals_table);

const mp_obj_module_t c_panel_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_panel_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_panel, c_panel_module);
