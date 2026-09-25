/* tulip2 driver for the nulllab mini-joystick module, an I2C thumbstick
 * with four keys at 0x5A on the shared shell bus. Reads it and PUSHES
 * abstract pad state into surfer's feed API (surf_pad_* in surfer.h):
 * the left analog stick, a d-pad derived from it, and the face buttons
 * on pad slot 0. See minijoy.c for the wiring (3.3 V, not the README's
 * 5 V) and the register map. Start the driver task once at boot. */
#ifndef TULIP_MINIJOY_H
#define TULIP_MINIJOY_H

#include <stdbool.h>

void minijoy_init(void);
bool minijoy_present(void);   /* answering right now */

#endif /* TULIP_MINIJOY_H */
