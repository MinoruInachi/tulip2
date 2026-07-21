/* amy's i2s.c compiled with AMYBOARD — as one wrapper TU, so the define
 * travels WITH the file. It cannot be a cmake per-file property: the MP
 * esp32 build compiles usermod sources into two targets in different
 * cmake directory scopes (the main component archive and the elf), and
 * a directory-scoped property reaches only one of them — the two copies
 * then differ and the link explodes in multiple-definition errors.
 *
 * Why AMYBOARD here at all: it selects amy's slave-role I2S with the
 * external 512*fs MCLK — exactly the AMYboard-shell hardware (PCM9211
 * is clock master). It is scoped to this one TU because elsewhere in
 * amy the same define implies a TinyUSB MIDI gadget this build doesn't
 * have (the OTG port is surfer's USB host). */
#define AMYBOARD 1
#include "i2s.c"
