/* Where the radio's packet memory comes from.
 *
 * ESP-Hosted (the SDIO link to the C6) allocates every transfer buffer
 * from INTERNAL DMA RAM and checks the result with assert() -- which
 * this build compiles out, as MicroPython's does. About 84 KB of that
 * RAM is free on an idle Tulip, and received packets nobody has read
 * yet live in it too. So a program that takes packets slower than they
 * arrive (a download being written to the SD card) ran it dry, and the
 * driver carried on with a NULL buffer: CMD53 was sent to the C6 with
 * nowhere for its data to land, the link lost step, the next write came
 * back CRC error (0x109), then 0x107, and esp_hosted restarts the chip.
 * Caught in a trace of the controller on the Elecrow prototype,
 * 2026-12-10: the last good transfer was followed by a 15 KB read with
 * a NULL pointer. The same missing check is a store fault to NULL in
 * sdio_push_pkt_to_queue when it is the packet buffer that fails.
 *
 * There are 32 MB of PSRAM and the P4's SDMMC can DMA to it
 * (SOC_SDMMC_PSRAM_DMA_CAPABLE), so packets go there:
 *
 *   a stream of several packets, or a packet's copy for lwIP -> PSRAM
 *   a single packet buffer or a register read -> internal, and PSRAM
 *   when that is full
 *
 * Hosted reaches its allocators through a table, g_hosted_osi_funcs, so
 * this replaces two entries of it and nothing in the component changes.
 * A constructor, because Hosted starts itself from one; which of the two
 * runs first does not matter, since every block is freed with free().
 */
#include <stdbool.h>
#include <stdlib.h>
#include "esp_heap_caps.h"
#include "esp_hosted_os_abstraction.h"

#define CAPS_INT    (MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA | MALLOC_CAP_8BIT)
#define CAPS_EXT    (MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)

/* above one packet's buffer (1536), so only a stream */
#define STREAM_MIN  2048
/* a payload copy; smaller is Hosted's own handles, left where they were */
#define COPY_MIN    256

static void *tulip_hosted_malloc_align(size_t size, size_t align)
{
    bool ext = size >= STREAM_MIN;
    void *p = heap_caps_aligned_alloc(align, size, ext ? CAPS_EXT : CAPS_INT);
    if (!p)
        p = heap_caps_aligned_alloc(align, size, ext ? CAPS_INT : CAPS_EXT);
    return p;
}

static void *tulip_hosted_malloc(size_t size)
{
    if (size < COPY_MIN)
        return malloc(size);
    void *p = heap_caps_malloc(size, CAPS_EXT);
    return p ? p : malloc(size);
}

__attribute__((constructor)) static void tulip_hosted_mem(void)
{
    g_hosted_osi_funcs._h_malloc = tulip_hosted_malloc;
    g_hosted_osi_funcs._h_malloc_align = tulip_hosted_malloc_align;
}
