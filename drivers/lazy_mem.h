/* Buffers for features that are not always in use.
 *
 * A `static char x[16384]` is INTERNAL RAM on the P4 from power-on,
 * whether or not anybody ever opens the app it is for, and internal RAM
 * is what this machine runs out of: 2026-12-23, 4 bytes free with three
 * apps open, and the USB camera black because its driver could not have
 * one kilobyte. So a buffer that belongs to a feature is allocated when
 * the feature is first used, and in PSRAM unless it is hot.
 *
 *   tulip_ext_calloc   PSRAM (32 MB). The default choice.
 *   tulip_hot_calloc   internal if there is room, else PSRAM.
 *
 * Both zero, both return NULL on failure, both are freed with free().
 * Off the device they are calloc. */
#ifndef TULIP_LAZY_MEM_H
#define TULIP_LAZY_MEM_H

#include <stdlib.h>

#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
static inline void *tulip_ext_calloc(size_t n)
{
    return heap_caps_calloc(1, n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}
static inline void *tulip_hot_calloc(size_t n)
{
    void *p = heap_caps_calloc(1, n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    return p ? p : tulip_ext_calloc(n);
}
#else
static inline void *tulip_ext_calloc(size_t n) { return calloc(1, n); }
static inline void *tulip_hot_calloc(size_t n) { return calloc(1, n); }
#endif

#endif /* TULIP_LAZY_MEM_H */
