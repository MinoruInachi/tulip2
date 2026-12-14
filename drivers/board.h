/* Which board this firmware is for, and every GPIO that differs.
 *
 * ONE HEADER, because a pin written in two drivers is two places to get
 * it wrong, and on these boards wrong is not a dead feature: a reset
 * line driven by a driver that thinks it is something else resets the
 * radio, and an I2S clock read off the wrong pin is a silent machine.
 *
 * TULIP_BOARD_ELECROW_V1 comes from micropython.cmake, keyed on
 * MICROPY_BOARD. A cmake definition is read at configure time and
 * cached -- the trap PANEL= and USB= dodge with generated headers -- and
 * it is safe HERE for the reason it is not there: each board builds in
 * its own build-<BOARD> directory, so the value can never change under
 * a build dir that already exists.
 *
 * The EV board's numbers are the bench wiring (docs/bench_wiring.md);
 * the Elecrow's are the schematic of 2026-10-28
 * (ESP32-P4 Display 9.0 inch TULIP CC, docs/hardware/), read pin by pin
 * and traced to the far end of each net. The 10-13 sheet this was first
 * written from had BCLK and DOUT swapped, MIDI in on 11, and the C6's
 * EN on 32; the boards that shipped are the 10-28 sheet.
 */
#pragma once

#ifndef TULIP_BOARD_ELECROW_V1
#define TULIP_BOARD_ELECROW_V1 0
#endif

#if TULIP_BOARD_ELECROW_V1

#define TULIP_BOARD_NAME       "ELECROW_V1"

/* ONE I2C bus for everything: touch, PCM9211, GP8413, ADS1015, the STC8
 * power MCU, and (through BSS138 level shifters) both external I2C
 * jacks and the case connector. The EV board kept touch on its own
 * controller; here there is nothing to keep it on. */
#define BOARD_I2C_SDA          45
#define BOARD_I2C_SCL          46
#define BOARD_TOUCH_ON_SHELL   1     /* touch shares the shell bus */
#define BOARD_TOUCH_INT        6
#define BOARD_TOUCH_RST        7

#define BOARD_HUB_RST          28    /* CH334F RESET#, active low */
#define BOARD_LCD_RST          30
#define BOARD_LCD_BL_PWM       31    /* MT9201 EN: dimmable */
#define BOARD_LCD_BL_POWER     29    /* its FET is unfitted and 0R-bridged;
                                      * driven high anyway, for a board
                                      * that fits it */

/* The PCM9211 is the clock master (AMYboard's topology): MCLK is its
 * 512fs SCK coming IN, and the P4 is an I2S slave. */
#define BOARD_I2S_MCLK         24
#define BOARD_I2S_BCLK         23    /* I2S_SCLK, R113 to the PCM9211 BCK */
#define BOARD_I2S_LRCLK        21
#define BOARD_I2S_DOUT         22    /* I2S_SDOUT, R117 to "AMYOUT" */
#define BOARD_I2S_DIN          25

/* MIDI out is AMYboard's two-leg TRS: the UART drives one leg, the
 * other is held HIGH as the current source, and which is which is the
 * TRS type (A or B). amy_connector.c in tulipcc is where this shape
 * comes from. Type A, the MMA's, is the default. */
#define BOARD_MIDI_IN          13
#define BOARD_MIDI_OUT_A       12
#define BOARD_MIDI_OUT_B       11
#define BOARD_MIDI_OUT         BOARD_MIDI_OUT_A
#define BOARD_MIDI_OUT_HIGH    BOARD_MIDI_OUT_B

/* through the ULN2003A, as on the bench: inverted in, not out */
#define BOARD_GATE_OUT         47
#define BOARD_GATE_IN          48

/* THE CARD IS 4-BIT, WITH ITS PADS TURNED DOWN. IDF drives slot 0's
 * pins at strength 3, and on this board (no series resistors on the
 * card's lines) a sustained 4-bit write with the radio on then times the
 * controller out (0x107), which takes the radio's link down with it and
 * esp_hosted restarts the chip. Measured on the first prototype,
 * 2026-12-10, wifi on: drive 3 failed 10 runs of 12; drive 0-2 never
 * failed, 20 and 40 MHz. drivers/sdcard_p4.c applies it. */
#define BOARD_SD_WIDTH         4
#define BOARD_SD_DRIVE         1

/* CV IN: raw = ZERO + PER_VOLT * volts. This board's input divider is
 * 39.7K from the jack, 25.5K to 3V3 and 16.2K to ground, which is
 * raw = 16400 + 3195 V and so reads only +/-5.1 V; the EV rig's shell
 * has another. Measured with CV out looped into CV in, 2026-12-10, and
 * so only as true as CV out, which no meter has checked on this board. */
#define BOARD_CV_IN_ZERO       16885
#define BOARD_CV_IN_PER_VOLT   3178

#else  /* the ESP32-P4(X)-Function-EV boards and the bench rigs */

#define TULIP_BOARD_NAME       "EV"

#define BOARD_I2C_SDA          32    /* J1-26 */
#define BOARD_I2C_SCL          33    /* J1-29 */
#define BOARD_TOUCH_ON_SHELL   0     /* touch has controller 1, 7/8 */

#define BOARD_I2S_MCLK         20
#define BOARD_I2S_BCLK         21
#define BOARD_I2S_LRCLK        22
#define BOARD_I2S_DOUT         23
#define BOARD_I2S_DIN           6

#define BOARD_MIDI_IN          46
#define BOARD_MIDI_OUT         47
#define BOARD_MIDI_OUT_HIGH    -1    /* the FeatherWing has one TX */

#define BOARD_GATE_OUT          2
#define BOARD_GATE_IN           3
#define BOARD_SD_WIDTH         4
#define BOARD_SD_DRIVE         3   /* IDF's own; untested lower */
#define BOARD_CV_IN_ZERO       20080   /* amy_p4.c's cv_read_task says how */
#define BOARD_CV_IN_PER_VOLT   2003

#endif
