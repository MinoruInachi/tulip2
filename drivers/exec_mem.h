/* exec_mem.h -- where code loaded at run time goes on the P4.
 *
 * Two callers: the .tx loader (exec.c) and the on-device C compiler
 * (cc.c). Both used to ask for MALLOC_CAP_EXEC and take what came.
 *
 * WHAT CAME WAS THE LOW-POWER RAM, AND IT RUNS CODE 40 TIMES SLOWER.
 * Measured on the Elecrow board, 2026-12-21: a .tx program filling the
 * screen took 988 ms a frame, and the same file loaded into PSRAM took
 * 23.7. Its own address said why: 0x50108800, the 32 KB of LP RAM
 * (CONFIG_ESP_SYSTEM_ALLOW_RTC_FAST_MEM_AS_HEAP makes it a heap, and it
 * carries MALLOC_CAP_EXEC). The main internal RAM is tried first, but a
 * running Tulip has almost none of it free -- 2.5 KB, largest block
 * 992 bytes, read off esp32.idf_heap_info(esp32.HEAP_EXEC) -- so
 * anything bigger than that fell through to the LP RAM, which the HP
 * cores reach over a slow bus.
 *
 * So: internal RAM only if it really is the fast internal RAM,
 * otherwise PSRAM, which runs code at full speed through the cache.
 * BOTH KINDS need the cache told once the bytes are in (exec_mem_ready):
 * they were written through the data cache and are fetched through the
 * instruction cache. Internal RAM too, on this chip
 * (SOC_CACHE_INTERNAL_MEM_VIA_L1CACHE). It was skipped until 2026-12-23,
 * and a small program loaded where an earlier one had been ran the
 * earlier one's instructions: a load fault in the middle of nowhere.
 */
#ifndef TULIP_EXEC_MEM_H
#define TULIP_EXEC_MEM_H

#include <stdint.h>
#include <stddef.h>
#include "esp_heap_caps.h"
#include "esp_cache.h"
#include "esp_memory_utils.h"
#include "soc/soc.h"

#define EXEC_MEM_INTERNAL 1
#define EXEC_MEM_PSRAM    2

static inline int exec_mem_is_lp(const void *p)
{
    uintptr_t a = (uintptr_t)p;
    return a >= SOC_RTC_DRAM_LOW && a < SOC_RTC_DRAM_HIGH;
}

/* `psram_only` skips internal RAM. *where says which it got. Free with
 * heap_caps_free(). The size is rounded up to a cache line, and that
 * much is what exec_mem_ready() must be told. */
static inline void *exec_mem_alloc(size_t *size, int psram_only, int *where)
{
    size_t n = (*size + 63u) & ~(size_t)63u;
    void *p = NULL;
    *size = n;
    if (!psram_only) {
        /* whole cache lines, or the sync would throw a neighbour's away */
        p = heap_caps_aligned_alloc(64, n, MALLOC_CAP_EXEC);
        if (p != NULL && exec_mem_is_lp(p)) {
            heap_caps_free(p);
            p = NULL;
        }
        if (p != NULL) {
            *where = EXEC_MEM_INTERNAL;
            return p;
        }
    }
    p = heap_caps_aligned_alloc(64, n, MALLOC_CAP_SPIRAM);
    *where = p ? EXEC_MEM_PSRAM : 0;
    return p;
}

/* Call once the image is written and before the first jump into it. */
static inline void exec_mem_ready(void *p, size_t size)
{
    esp_cache_msync(p, size, ESP_CACHE_MSYNC_FLAG_DIR_C2M
                    | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
    esp_cache_msync(p, size, ESP_CACHE_MSYNC_FLAG_DIR_M2C
                    | ESP_CACHE_MSYNC_FLAG_TYPE_INST);
    __asm__ volatile("fence.i");
}

#endif
