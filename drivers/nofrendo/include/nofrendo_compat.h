/* nofrendo_compat.h -- TULIP: the one header this vendored copy adds.
**
** The tree we vendored (giltal/RetroESP32-P4) had been ported to ESP-IDF in
** place, so a handful of core files reached straight for <esp_attr.h>. tulip2
** builds the same sources for three targets and only one of them is an ESP,
** so the reach is answered here instead of being #ifdef'd at each site --
** surfer's rule that platform code lives in one place, applied to a library we
** do not own.
**
** The surface is placement attributes and nothing else. Two matter on the P4
** and both are load-bearing THERE and meaningless anywhere else: IRAM_ATTR
** keeps the 6502 dispatch out of flash, and EXT_RAM_BSS_ATTR pushes the two
** big zero-init arrays (the 256x240 frame buffer, the 6502 null page) into
** PSRAM instead of the 768 KB of internal SRAM. Off-device they expand to
** nothing and the allocations land wherever the linker likes, which is right.
*/
#ifndef NOFRENDO_COMPAT_H
#define NOFRENDO_COMPAT_H

#ifdef ESP_PLATFORM
#include "esp_attr.h"
#else
#ifndef IRAM_ATTR
#define IRAM_ATTR
#endif
#ifndef DRAM_ATTR
#define DRAM_ATTR
#endif
#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR
#endif
#ifndef EXT_RAM_ATTR
#define EXT_RAM_ATTR
#endif
#endif /* ESP_PLATFORM */

/* ...except for the FRAME BUFFER, which is the one array hot enough to be
** worth internal SRAM on the P4 -- so it gets an attribute of its own
** rather than the blanket EXT_RAM_BSS_ATTR the upstream port gave it.
**
** That upstream choice came from an S3, where internal SRAM is 512 KB
** and 64 KB of it is a lot to spend. The P4 has 768 KB, and the 64 KB
** buys back real time: this buffer is written per pixel by the PPU and
** read per pixel by tulip2's palette blit, twice over every frame.
** Measured on the P4X before the move, per console frame: 6502+PPU
** 4.64 ms and the blit 2.52 ms, the latter moving 172 KB in and out at
** an effective 68 MB/s -- about 17 cycles a pixel for a load, a table
** lookup and a store, which is PSRAM latency and not arithmetic.
**
** Empty means "wherever the linker likes", which on ESP_PLATFORM is
** internal .bss and off-device is the only option anyway. */
#define NOFRENDO_HOT_BSS

#endif /* NOFRENDO_COMPAT_H */
