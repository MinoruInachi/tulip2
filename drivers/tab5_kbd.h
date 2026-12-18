/* M5Stack Tab5 Keyboard: the accessory that docks under the Tab5.
 *
 * An STM32 on its own I2C bus (controller 1, SDA GPIO 0, SCL GPIO 1,
 * address 0x6D, interrupt on GPIO 50), read in its HID mode. What this
 * hands over is a HID BOOT REPORT -- modifier byte, reserved, six held
 * usages -- every time the held set changes, and drivers/usb_input.c
 * decodes it exactly as it decodes a USB keyboard's, so a key means the
 * same thing whichever keyboard it came from. No-ops on other boards. */
#pragma once

#include <stdbool.h>
#include <stdint.h>

/* start the reader task (once; later calls do nothing) */
void tab5_kbd_start(void);

/* the next boot report, if one is waiting: false when none is. Called
 * from the USB task, which owns the decode. */
bool tab5_kbd_take(uint8_t report[8]);

/* is a keyboard docked and answering */
bool tab5_kbd_connected(void);

/* the last events as read, oldest first: pairs of (modifier, usage),
 * a usage of 0 being a release. Returns how many pairs were written. */
int tab5_kbd_recent(uint8_t *pairs, int max);

/* counters: events read, i2c errors, reports dropped (ring full) */
void tab5_kbd_stats(uint32_t *events, uint32_t *errors, uint32_t *drops);
