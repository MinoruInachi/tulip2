/* nofrendo_compat.h -- TULIP: the one header this vendored copy adds.
**
** The tree we vendored (giltal/RetroESP32-P4) had been ported to ESP-IDF in
** place, so a handful of core files reached straight for <esp_attr.h>. tulip5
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

#endif /* NOFRENDO_COMPAT_H */
