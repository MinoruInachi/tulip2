"""sdbench — what the card slot actually does, in MB/s.

    import sdbench          # runs it and prints
    sdbench.run(mb=8)       # a longer pass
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


def _mbps(nbytes, ms):
    if ms <= 0:
        return float("inf")
    return (nbytes / 1048576.0) / (ms / 1000.0)


def run(mb=DEFAULT_MB, where="/sd", chunk=CHUNK, keep=False):
    """Write then read `mb` megabytes. Returns (write_mbps, read_mbps)."""
    total = int(mb * 1048576)
    n = total // chunk
    total = n * chunk                      # whole chunks only
    path = (where.rstrip("/") + "/") if where else ""
    path += "sdbench.tmp"

    buf = bytearray(chunk)                 # once — see the module docstring
    for i in range(chunk):
        buf[i] = i & 0xFF

    print("sdbench: %s, %d x %d bytes = %.1f MB"
          % (path, n, chunk, total / 1048576.0))
    # SAY WHAT BUS THIS IS, always. sd.mount() falls back silently, and
    # MB/s with no width and clock beside it is a number you cannot
    # interpret -- 1.6 MB/s is a broken 4-bit link and a perfectly
    # healthy 1-bit one, and they look identical in a benchmark.
    if where:
        try:
            import sd
            r = sd.rung()
            if r:
                print("  bus: %d-bit at %d Hz (%.1f MB/s of raw bandwidth)"
                      % (r[0], r[1], r[0] * r[1] / 8.0 / 1048576.0))
        except ImportError:
            pass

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


def compare(mb=DEFAULT_MB):
    """The card against the internal flash, same test both times."""
    print("-- sd card --")
    sd_w, sd_r = run(mb, "/sd")
    print("-- internal flash --")
    fl_w, fl_r = run(mb, "")
    print("sd/flash: write %.2fx, read %.2fx"
          % (sd_w / fl_w if fl_w else 0, sd_r / fl_r if fl_r else 0))


run()
