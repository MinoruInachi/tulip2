/* tulip5 driver for the Pimoroni Qw/ST Pad, an I2C game controller.
 * Reads the pad's I/O expander and PUSHES abstract pad state into
 * surfer's feed API (surf_pad_* in surfer.h) — surfer never learns it
 * was i2c, and a game reading `surfer.pad(0)` cannot tell it from the
 * USB gamepad in usb_input.c. Start the driver task once at boot. */
#ifndef TULIP_QWSTPAD_H
#define TULIP_QWSTPAD_H

/* One per address jumper setting, mapped onto surfer's four pad slots.
 * Keep <= SURF_MAX_PADS. */
#define QWSTPAD_MAX 4

void qwstpad_init(void);
int  qwstpad_count(void);   /* pads answering right now */

#endif /* TULIP_QWSTPAD_H */
