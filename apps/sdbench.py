"""sdbench — what the card slot actually does, in MB/s.

    import sdbench
    sdbench.run()           # 4 MB write+read on /sd
    sdbench.align_test()    # plain vs cache-line-aligned buffer
    sdbench.sweep()         # the same MB at several chunk sizes
    sdbench.run(where="")   # the internal flash, for comparison

Prints rather than presenting, so it is not an app the launcher lists —
`bench.py`'s shape and for its reason.

Four things it does deliberately, because a naive loop measures the wrong
thing on this machine:

- **It writes a REAL file through the filesystem**, not raw blocks. Raw
  `readblocks`/`writeblocks` measures the card and the bus; what anybody
  here actually experiences is FATFS on top of that, and the gap between
  the two is the interesting part rather than an error.
- **The buffer is allocated ONCE and reused.** A fresh bytearray per
  chunk measures MicroPython's allocator and the GC as much as the card,
  and on a fragmented heap it measures the GC almost entirely.
- **The write is FLUSHED and the file CLOSED inside the timing.** FATFS
  buffers, the card has its own cache, and a number that excludes the
  flush is a number for data that is not on the card yet — which is
  precisely the number that flatters a benchmark and lies to a user.
- **The read re-opens the file rather than rewinding**, and reading back
  the file just written is deliberately the WARM case. A cold read would
  need a card that has not just been written to; this measures what an
  app re-reading its own data gets.

Numbers to expect: a 4-bit SDMMC bus at 40 MHz is ~20 MB/s of raw
bandwidth, and no card and no filesystem reaches that. Anything in the
single-digit MB/s is ordinary for FATFS on a class-10 card; under 1 MB/s
on writes usually means the card is falling back to 1-bit or the freq
negotiated down — `sd.mount()` reports which it got.
"""
import os
import time

CHUNK = 8192          # a comfortable multiple of the 512-byte block
DEFAULT_MB = 4

# THE CACHE LINE, and on this machine it is the whole story of SD speed.
#
# IDF's sdmmc_write_sectors takes a fast path (one DMA transfer for the
# whole run of sectors) only when the buffer passes
# sdmmc_host_check_buffer_alignment, which is:
#
#     is_aligned = (buf % alignment == 0) && (size % alignment == 0)
#
# with `alignment` the CACHE LINE — 64 here (CONFIG_CACHE_L2_CACHE_LINE_SIZE).
# Fail it and the driver falls back to a loop that memcpy's and writes ONE
# 512-byte sector at a time, which measured ~306 us per sector against
# 25.6 us of actual payload at 4-bit/40 MHz.
#
# A MicroPython bytearray off the GC heap is 4-byte aligned at best, so it
# fails essentially always. The LENGTH half was never the problem: 8192 and
# every other chunk here is already a multiple of 64.
#
# NOTE what this is NOT. PSRAM is fine on the P4 —
# SOC_SDMMC_PSRAM_DMA_CAPABLE is 1 and the P4 is the only chip in IDF that
# declares it, so the `esp_ptr_external_ram` half of that condition is
# compiled out on this board. The first theory here was "PSRAM cannot DMA";
# it was wrong, and alignment is what was left.
ALIGN = 64


def _mbps(nbytes, ms):
    if ms <= 0:
        return float("inf")
    return (nbytes / 1048576.0) / (ms / 1000.0)


def _buf(chunk, align):
    """(buffer, address) — optionally starting on an `align` boundary.

    Over-allocate by `align` and hand back a memoryview starting at the
    first aligned byte inside it. The memoryview keeps the bytearray
    alive, and MicroPython passes a memoryview's own base+offset pointer
    through the buffer protocol — so the alignment survives all the way
    down to disk_write, PROVIDED FATFS takes its multi-sector fast path
    and hands the caller's pointer straight to the driver. If it copies
    through its window buffer instead, ours never reaches the driver and
    this test will show no difference, which is itself the answer.
    """
    if not align:
        b = bytearray(chunk)
        return b, _addr(b)
    raw = bytearray(chunk + align)
    a = _addr(raw)
    if a is None:
        return memoryview(raw)[:chunk], None
    off = (-a) % align
    return memoryview(raw)[off:off + chunk], a + off


def _addr(b):
    try:
        import uctypes
        return uctypes.addressof(b)
    except (ImportError, TypeError):
        return None


def run(mb=DEFAULT_MB, where="/sd", chunk=CHUNK, keep=False, quiet=False,
        align=0):
    """Write then read `mb` megabytes. Returns (write_mbps, read_mbps).

    `align=64` puts the buffer on a cache line — see ALIGN above."""
    total = int(mb * 1048576)
    n = total // chunk
    total = n * chunk                      # whole chunks only
    path = (where.rstrip("/") + "/") if where else ""
    path += "sdbench.tmp"

    buf, addr = _buf(chunk, align)         # once — see the module docstring
    for i in range(chunk):
        buf[i] = i & 0xFF

    if not quiet:
        print("sdbench: %s, %d x %d bytes = %.1f MB"
              % (path, n, chunk, total / 1048576.0))
    # SAY WHAT BUS THIS IS, always. sd.mount() falls back silently, and
    # MB/s with no width and clock beside it is a number you cannot
    # interpret -- 1.6 MB/s is a broken 4-bit link and a perfectly
    # healthy 1-bit one, and they look identical in a benchmark.
    if where and not quiet:
        try:
            import sd
            r = sd.rung()
            if r:
                print("  bus: %d-bit at %d Hz (%.1f MB/s of raw bandwidth)"
                      % (r[0], r[1], r[0] * r[1] / 8.0 / 1048576.0))
        except ImportError:
            pass
    if not quiet and addr is not None:
        print("  buffer at 0x%08x, %d-byte aligned: %s"
              % (addr, ALIGN, "YES" if addr % ALIGN == 0 else "no"))

    # ---- write ----
    t0 = time.ticks_ms()
    f = open(path, "wb")
    try:
        for _ in range(n):
            f.write(buf)
    finally:
        f.close()                          # the flush is part of the write
    wms = time.ticks_diff(time.ticks_ms(), t0)

    # ---- read ----
    t0 = time.ticks_ms()
    f = open(path, "rb")
    got = 0
    try:
        while True:
            b = f.readinto(buf)            # into the SAME buffer
            if not b:
                break
            got += b
    finally:
        f.close()
    rms = time.ticks_diff(time.ticks_ms(), t0)

    w, r = _mbps(total, wms), _mbps(got, rms)
    if not quiet:
        print("  write %7.2f MB/s  (%d ms)" % (w, wms))
        print("  read  %7.2f MB/s  (%d ms)" % (r, rms))
    if got != total:
        print("  !! read back %d of %d bytes" % (got, total))

    if not keep:
        try:
            os.remove(path)
        except OSError:
            pass
    return w, r


def sweep(mb=2, where="/sd"):
    """The same MB at several chunk sizes. Where the cost IS.

    A bus doing 8% of its raw bandwidth on reads and 1.3% on writes is
    not a slow bus and not a slow card — it is a per-transfer cost being
    paid too many times. This says which: throughput that climbs steeply
    with chunk size is overhead per call (MicroPython's block layer,
    FATFS's sector handling, or a bounce copy for DMA out of PSRAM), and
    throughput that stays flat is the card or the link, in which case the
    chunk size was never the question.

    512 bytes is one SD sector — the worst case, and the one that shows
    the per-call floor most clearly. 256 KB is far past any cluster size
    and should be near the ceiling if the ceiling is reachable at all."""
    print("chunk      write MB/s   read MB/s")
    for c in (512, 4096, 16384, 65536, 262144):
        try:
            w, r = run(mb, where, chunk=c, quiet=True)
        except MemoryError:
            print("%6d     -- out of memory for the buffer" % c)
            continue
        print("%6d   %10.2f  %10.2f" % (c, w, r))


def align_test(mb=2, where="/sd", chunk=CHUNK):
    """The same test with a plain buffer and a cache-line aligned one.

    THE ONE MEASUREMENT THAT MATTERS HERE. If aligning the buffer lifts
    throughput, the per-sector fallback in sdmmc_write_sectors is the
    whole cost and every app on this machine can have the fast path for
    the price of a 64-byte offset. If it changes nothing, then FATFS is
    copying through its own window buffer and our alignment never reaches
    the driver — in which case the fix has to live in C, as a persistent
    aligned bounce buffer, and no amount of care in Python will do it."""
    print("chunk %d, %d MB each way" % (chunk, mb))
    out = {}
    for align in (0, ALIGN):
        try:
            w, r = run(mb, where, chunk=chunk, quiet=True, align=align)
        except MemoryError:
            print("  align=%-3d  -- out of memory" % align)
            continue
        out[align] = (w, r)
        print("  align=%-3d  write %6.2f MB/s   read %6.2f MB/s"
              % (align, w, r))
    if 0 in out and ALIGN in out and out[0][0] and out[0][1]:
        print("  aligned is %.2fx write, %.2fx read"
              % (out[ALIGN][0] / out[0][0], out[ALIGN][1] / out[0][1]))
    return out


def compare(mb=DEFAULT_MB):
    """The card against the internal flash, same test both times."""
    print("-- sd card --")
    sd_w, sd_r = run(mb, "/sd")
    print("-- internal flash --")
    fl_w, fl_r = run(mb, "")
    print("sd/flash: write %.2fx, read %.2fx"
          % (sd_w / fl_w if fl_w else 0, sd_r / fl_r if fl_r else 0))

