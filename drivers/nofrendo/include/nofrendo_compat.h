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

/* ...and the FRAME BUFFER, the one array hot enough to want internal SRAM
** on the P4: the PPU writes it per pixel and tulip2's palette blit reads it
** per pixel. In PSRAM it cost about 4% of a console frame. It was a static
** array, 64 KB of internal RAM held from boot on a machine where nobody was
** playing anything; TULIP allocates it with a cart and frees it after
** (bmp_free_shared), internal if there is room and PSRAM if not.
**
** nes.c lends the allocator, as it lends the clock: ESP's headers bring in
** stdbool.h, which fights noftypes.h's own bool, so they cannot come in here.
** Unset (tools/nes_harness.c) it is calloc. Zeroed; freed with free(). */
#include <stddef.h>
extern void *(*nofrendo_calloc)(size_t n, int hot);
extern void *nofrendo_zalloc(size_t n, int hot);

#endif /* NOFRENDO_COMPAT_H */
