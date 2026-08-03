/* nes_host.h -- nofrendo, with the host owning the loop.
 *
 * The surface drivers/nes.c (the c_nes MicroPython module) drives. Nothing in
 * here knows about MicroPython or about surfer; it takes a ROM in memory and
 * writes RGB565 into a buffer somebody else owns, which is what makes it
 * testable from a plain C harness (tools/nes_harness.c) with no VM and no
 * window.
 */
#ifndef TULIP_NES_HOST_H
#define TULIP_NES_HOST_H

#include <stddef.h>
#include <stdint.h>

/* int, not bool, for every yes/no below -- deliberately. nofrendo predates
 * <stdbool.h> and rolls its own `typedef enum { false, true } bool` in
 * noftypes.h, so a header included on BOTH sides of that boundary (nes_host.c
 * sees nofrendo's, drivers/nes.c sees MicroPython's) cannot name `bool`
 * without one of the two failing to compile. int is the portable answer and
 * costs nothing at a C API edge. */

/* The NES draws 256x240 but shows 256x224 -- nofrendo crops eight scanlines
 * top and bottom, which is what a CRT's overscan ate and what every cart is
 * composed for. This is the size of the picture, and so the size of the image
 * the app makes. */
#define NES_HOST_W 256
#define NES_HOST_H 224

/* Controller bits, straight from nesinput.h so the app can name them without
 * pulling nofrendo's headers into the module. */
#define NES_PAD_A      0x01
#define NES_PAD_B      0x02
#define NES_PAD_SELECT 0x04
#define NES_PAD_START  0x08
#define NES_PAD_UP     0x10
#define NES_PAD_DOWN   0x20
#define NES_PAD_LEFT   0x40
#define NES_PAD_RIGHT  0x80

/* Start a cart. `rom` is the whole .nes file and MUST stay alive and unmoved
 * until nes_host_stop(): nofrendo does not copy it, it points its PRG and CHR
 * banks straight into these bytes (nes_rom.c's rom_loadrom, which the ESP32
 * port rewrote from fread into pointer arithmetic). Returns NULL on success,
 * else a static string saying what was wrong. */
const char *nes_host_start(const uint8_t *rom, size_t len);

void nes_host_stop(void);
int nes_host_running(void);

/* Run exactly one NES frame and write the picture to `dst` as RGB565.
 * `stride_bytes` is dst's row pitch, so the caller can hand us a window into a
 * bigger image. Returns false once the cart has powered itself off.
 *
 * The conversion happens INSIDE this call, from nofrendo's own blit callback,
 * so the 8bpp intermediate is never copied twice. */
int nes_host_frame(uint16_t *dst, int stride_bytes);

/* Latch controller 1. `bits` is an OR of NES_PAD_*; it stays set until the
 * next call, because a NES pad is a level and not an edge. */
void nes_host_pad(uint32_t bits);

/* Soft reset, the console's own reset button. */
void nes_host_reset(void);

#endif /* TULIP_NES_HOST_H */
