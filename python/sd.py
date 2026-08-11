"""sd — the card slot, mounted at /sd.

    import sd
    sd.mount()                 # -> "/sd", or raises with a real reason
    cd("/sd")                  # pysh, like any other directory
    buf = sd.buffer(8192)      # 4-6x faster I/O -- read buffer()'s note
    sd.info()                  # (bytes_total, bytes_free)
    sd.umount()

**NOT MOUNTED AT BOOT, deliberately.** fs.setup() chdirs into the user's
directory and puts it on sys.path; a card mounted there too would make
`import foo` depend on what somebody left in a slot, and a card pulled
while the cwd is inside it leaves the machine standing in a directory
that no longer exists. So this is something you ask for.

**THE CARD'S IO RAIL IS NOT THE SDMMC PERIPHERAL'S.** On the P4
`SOC_SDMMC_IO_POWER_EXTERNAL` is 1 — an external supply powers the card,
and on some P4 designs that is one of the chip's own LDO channels, which
MicroPython's machine_sdcard.c knows nothing about (grep it for
sd_pwr_ctrl: nothing). On a board wired that way `SDCard()` would talk to
a slot whose card has no power and fail with a timeout that explains
nothing.

`c_sd.power()` (drivers/sdcard_p4.c) is the tulip5 side of that, and
mount() calls it first.

**AN `<SDCard>` OBJECT IS NOT A WORKING CARD**, which is the trap here
and cost a wrong conclusion: `machine.SDCard(...)` only sets the host and
slot up — `sdcard_ensure_card_init` runs from the read/write/ioctl paths
and never from the constructor — so it succeeds with no card in the slot
and with no power to it. The first real transfer is FATFS's inside
`vfs.mount`, which is why an unpowered card looks like `OSError: 16` out
of MOUNT rather than a failure to open.

**WIDTH IS A SAFETY CHOICE HERE, not only a speed one.** Slot 0's data
lines are D0-D3 on GPIO 39-42, and D4-D7 on 45-48 — and this machine
drives MIDI on 46/47 (amy_p4.c). 4-bit never touches those; 8-bit would
put a UART TX on a card's data line. So 4 is the ceiling and 1 is the
fallback for a marginal card or long wires.
"""
import os
import vfs

SLOT = 0            # the P4's IOMUX slot: CLK 43, CMD 44, D0-D3 39-42
WIDTH = 4           # never 8 -- see the note above about MIDI on 46/47
FREQ = 40_000_000   # SD high-speed; drops to 20 MHz if the card refuses
MOUNT = "/sd"

_card = None
_rung = None      # (width, hz) that actually worked -- see rung()


def rung():
    """(width, hz) the RUNG THAT MOUNTED, or None.

    Worth asking before believing a benchmark, because the ladder below
    falls back silently and a card that landed on 1-bit gives a quarter
    of the numbers while looking like a slow card rather than a slow
    negotiation.

    BUT THIS IS WHAT WAS ASKED FOR, NOT WHAT WAS NEGOTIATED. `freq` is a
    CEILING -- machine.SDCard sets host.max_freq_khz and sdmmc_card_init
    settles on its own rate, which nothing here reads back. So this
    distinguishes the rungs from each other and must not be quoted as a
    measured bus speed; it was, once, and the false precision sent an
    afternoon chasing a negotiation problem that did not exist. The real
    cause of slow I/O here was buffer alignment -- see buffer()."""
    return _rung


def mount(path=MOUNT, width=WIDTH, freq=FREQ, fallback=True):
    """Mount the card. Returns the path; raises OSError if there is none.

    `fallback=False` tries ONLY the width and freq asked for, which is how
    you find out whether the top rung actually works rather than letting
    the ladder paper over it."""
    global _card, _rung
    if _card is not None:
        return path

    # POWER FIRST. Without this the card is unpowered and every rung
    # below fails identically with EBUSY -- measured, all four, down to
    # 400 kHz. See drivers/sdcard_p4.c for why MicroPython cannot do it.
    try:
        import c_sd
        c_sd.power(True)
    except ImportError:
        pass            # a build without the shim; the board may not need it

    import machine
    # THE MOUNT IS PART OF THE ATTEMPT, not something that happens after
    # a successful one. A card CONSTRUCTS at 40 MHz and then fails to
    # READ at it -- SDCard() only negotiates, and the first actual block
    # transfer is FATFS's, inside vfs.mount. Retrying only the
    # constructor therefore never retried the thing that fails: the
    # symptom is `OSError: 16` out of mount, which is FR_NOT_READY
    # (fresult_to_errno_table in vfs_fat_file.c) and reads as a busy
    # device rather than as "too fast".
    #
    # Each rung releases the slot before the next tries it, or the second
    # SDCard() finds the host still claimed by the first.
    last = None
    rungs = ((width, freq), (width, freq // 2), (1, freq // 2),
             (1, 400_000))             # SD's own init clock: the last resort
    if not fallback:
        rungs = rungs[:1]
    for w, f in rungs:
        card = None
        try:
            card = machine.SDCard(slot=SLOT, width=w, freq=f)
            vfs.mount(card, path)
            _card = card
            _rung = (w, f)
            if (w, f) != (width, freq):
                print("sd: fell back to %d-bit/%d Hz (asked %d-bit/%d)"
                      % (w, f, width, freq))
            return path
        except Exception as e:      # noqa: BLE001 -- reported below
            last = e
            if card is not None:
                try:
                    card.deinit()
                except Exception:   # noqa: BLE001 -- teardown must not raise
                    pass

    raise OSError("card would not mount at %d-bit/%d Hz or below (%s). "
                  "EBUSY here is FR_NOT_READY -- the card answered but "
                  "would not read; ENODEV would mean no filesystem on it."
                  % (width, freq, last))


def umount(path=MOUNT):
    """Unmount and release the card. Safe to call when nothing is mounted."""
    global _card, _rung
    try:
        vfs.umount(path)
    except OSError:
        pass
    if _card is not None:
        try:
            _card.deinit()
        except Exception:           # noqa: BLE001 -- teardown must not raise
            pass
        _card = None
    _rung = None
    try:
        import c_sd
        c_sd.power(False)
    except ImportError:
        pass


ALIGN = 64          # CONFIG_CACHE_L2_CACHE_LINE_SIZE on this chip


def buffer(n):
    """An `n`-byte buffer the SD driver can DMA straight out of.

    USE THIS FOR BULK FILE I/O AND NOTHING ELSE WILL MATTER AS MUCH.
    Measured on this board, 2 MB each way at 8 KB a time:

        plain bytearray   write 0.43 MB/s   read 1.56 MB/s
        aligned           write 2.48 MB/s   read 6.31 MB/s

    5.8x and 4.1x, for an offset.

    IDF's sdmmc_write_sectors DMAs the whole run of sectors in one go
    only if the buffer passes sdmmc_host_check_buffer_alignment --
    address AND length both a multiple of the cache line. Fail it and it
    falls back to a loop that memcpy's and transfers ONE 512-byte sector
    at a time: ~306 us per sector against 25.6 us of actual payload.
    A MicroPython bytearray is 4-byte aligned at best, so ordinary code
    fails it every time and never learns why -- the failure is silent and
    looks exactly like a slow card.

    The LENGTH half is the caller's: keep `n` a multiple of 64 (any
    sensible I/O size already is). PSRAM is fine -- the P4 is the one chip
    in IDF with SOC_SDMMC_PSRAM_DMA_CAPABLE, so where the buffer lives
    does not matter, only where it starts.
    """
    raw = bytearray(n + ALIGN)
    try:
        import uctypes
        off = (-uctypes.addressof(raw)) % ALIGN
    except (ImportError, TypeError):
        return memoryview(raw)[:n]      # no way to ask; no worse than before
    # The memoryview keeps `raw` alive, and MicroPython passes its own
    # base+offset through the buffer protocol -- which is what carries the
    # alignment down to disk_write.
    return memoryview(raw)[off:off + n]


def mounted():
    return _card is not None


def info(path=MOUNT):
    """(total, free) in BYTES. os.statvfs reports blocks; multiply."""
    s = os.statvfs(path)
    bsize, blocks, bfree = s[0], s[2], s[3]
    return blocks * bsize, bfree * bsize
