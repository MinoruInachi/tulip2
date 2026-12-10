"""sd — the card slot, mounted at /sd.

    import sd
    sd.mount()                 # -> "/sd", or raises with a real reason
    cd("/sd")                  # pysh, like any other directory
    buf = sd.buffer(8192)      # 4-6x faster I/O -- read buffer()'s note
    sd.info()                  # (bytes_total, bytes_free)
    sd.umount()
    sd.format()                # ERASE the card: a blank FAT32, a frame at a time

**MOUNTED AT BOOT NOW (2026-08-13), because the internal flash is
small and the card is where big things live** — breaks, ROMs, whole
apps downloaded from World. fs.setup() calls `boot()`, which mounts
quietly if a card answers and stays silent if none does. What survives
of the old caution is WHERE: the card is `/sd` and never the working
directory, so the cwd can never stand on a pulled card, and `/sd` goes
at the END of sys.path, so a name on the card can never shadow the
frozen environment or the user's own drawer. `fs.roots()` is the
data-folder twin of that path entry — anything that scans for content
by convention (an app's folder, recycle's breaks/) walks it.

On the desktop and web there is no slot; `TULIP_SD=/some/dir` makes
that directory the card, which is what lets every one of the
both-roots behaviours run headlessly.

**THE CARD'S IO RAIL IS NOT THE SDMMC PERIPHERAL'S.** On the P4
`SOC_SDMMC_IO_POWER_EXTERNAL` is 1 — an external supply powers the card,
and on some P4 designs that is one of the chip's own LDO channels, which
MicroPython's machine_sdcard.c knows nothing about (grep it for
sd_pwr_ctrl: nothing). On a board wired that way `SDCard()` would talk to
a slot whose card has no power and fail with a timeout that explains
nothing.

`c_sd.power()` (drivers/sdcard_p4.c) is the tulip2 side of that, and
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
import sys

SLOT = 0            # the P4's IOMUX slot: CLK 43, CMD 44, D0-D3 39-42
WIDTH = 4           # never 8 -- see the note above about MIDI on 46/47
try:
    import c_amy
    # the board says (board.h); a marginal one can ask for 1
    WIDTH = c_amy.pins().get("sd_width", WIDTH)
except (ImportError, AttributeError):
    pass
FREQ = 40_000_000   # SD high-speed; drops to 20 MHz if the card refuses
MOUNT = "/sd"

_card = None
_rung = None      # (width, hz) that actually worked -- see rung()
_path = None      # the ACTIVE mount point: /sd, or TULIP_SD's directory


def path():
    """The mounted card's directory, or None. This is the question to
    ask — `MOUNT` is only where a real card goes, and on a desktop the
    card is whatever TULIP_SD named."""
    return _path


def _pathify(p):
    """Importability: the card and its lib/ go at the END of sys.path,
    so nothing on a card can shadow the frozen environment or the
    user's own drawer — running from the card is opt-in by name."""
    for entry in (p, p + "/lib"):
        if entry not in sys.path:
            sys.path.append(entry)


def _unpathify(p):
    for entry in (p, p + "/lib"):
        if entry in sys.path:
            sys.path.remove(entry)


def boot():
    """fs.setup()'s call: mount if a card answers, silence if none.

    Returns the mount point or None, and never raises — an empty slot
    is the commonest state there is, not an error. `mount()` at the
    prompt is where the real reason lives when a card that should work
    does not."""
    global _path
    if _path is not None:
        return _path
    if sys.platform in ("linux", "darwin", "webassembly", "win32"):
        # no slot here; TULIP_SD names a directory that plays the card
        d = os.getenv("TULIP_SD") if hasattr(os, "getenv") else None
        if d:
            try:
                os.stat(d)
            except OSError:
                return None
            _path = d.rstrip("/")
            _pathify(_path)
            return _path
        return None
    try:
        return mount()
    except Exception:           # noqa: BLE001 -- empty slot, bad card
        return None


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
    global _card, _rung, _path
    if _card is not None:
        return path
    if formatting():
        raise OSError("the card is being formatted")

    # POWER FIRST. Without this the card is unpowered and every rung
    # below fails identically with EBUSY -- measured, all four, down to
    # 400 kHz. See drivers/sdcard_p4.c for why MicroPython cannot do it.
    try:
        import c_sd
        c_sd.power(True)
    except ImportError:
        pass            # a build without the shim; the board may not need it

    import machine
    import vfs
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
            # AFTER the mount: the card initialises on its first I/O and
            # that is what sets the pads to full drive (c_sd.drive).
            try:
                c_sd.drive()
            except (NameError, AttributeError):
                pass
            _card = card
            _rung = (w, f)
            _path = path
            _pathify(path)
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
    global _card, _rung, _path
    _unpathify(path)
    _path = None
    try:
        import vfs
        vfs.umount(path)
    except (ImportError, OSError):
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
    return _path is not None


def info(path=MOUNT):
    """(total, free) in BYTES. os.statvfs reports blocks; multiply."""
    s = os.statvfs(path)
    bsize, blocks, bfree = s[0], s[2], s[3]
    return blocks * bsize, bfree * bsize


# ---- formatting -------------------------------------------------------
#
# WRITTEN OUT BY HAND, and not with vfs.VfsFat.mkfs, which is FatFS's own
# and would do. That one zeroes the whole FAT one 512-byte sector at a
# time inside a single C call: thousands of writes, with the screen
# frozen for all of them. This writes 32 KB a frame from task.py, so
# there is a progress number to draw and the machine stays alive.
#
# THE CARD NEED NOT BE READABLE -- an exFAT card (how anything over 32 GB
# is sold, and which this build cannot read) or a damaged one is exactly
# what somebody is formatting -- so nothing here looks at what is on it.

_fmt = {"on": False, "pct": 0, "error": None}

CHUNK = 32768
MIN_BLOCKS = 131072                  # 64 MB, under which FAT32 is not legal


def formatting():
    """Is a format running right now?"""
    return _fmt["on"]


def format_state():
    """(running, percent, error) -- the error is None or a sentence about
    the last one that failed."""
    return _fmt["on"], _fmt["pct"], _fmt["error"]


def fat32_layout(blocks):
    """Where everything goes on a card of `blocks` 512-byte sectors: one
    partition, its data area starting on a 4 MB boundary (an SD card's
    own erase unit, near enough)."""
    if blocks < MIN_BLOCKS:
        raise OSError("too small for FAT32 (%d MB)" % (blocks // 2048))
    if blocks > 0xFFFFFFFF:
        raise OSError("too big for FAT32")
    if blocks < 532480:
        spc = 1
    elif blocks <= 16777216:         # 8 GB: 4 KB clusters
        spc = 8
    elif blocks <= 134217728:        # 64 GB: 32 KB, the SD standard's own
        spc = 64
    else:
        spc = 128
    align = 8192 if blocks >= 2097152 else 2048
    start = align
    size = blocks - start
    rsvd = 32
    fat = 0
    # the reserved area is padded until the data lands on the boundary
    fat = (size - rsvd + 128 * spc) // (128 * spc + 1)
    rsvd += -(start + rsvd + 2 * fat) % align
    clusters = (size - rsvd - 2 * fat) // spc
    return {"start": start, "size": size, "rsvd": rsvd, "fat": fat,
            "spc": spc, "clusters": clusters}


def format_steps(dev, blocks, label="TULIP", serial=None):
    """The format itself: a generator over a block device, yielding
    (sectors done, sectors in all) between writes. Raises OSError the
    moment a write is refused. The partition table goes on LAST, so a
    format that was interrupted is a blank card rather than one that
    looks fine and is not."""
    import struct
    import time
    L = fat32_layout(blocks)
    start, fat, spc = L["start"], L["fat"], L["spc"]
    if serial is None:
        serial = time.ticks_us() * 2654435761 & 0xFFFFFFFF
    f1 = start + L["rsvd"]
    data = f1 + 2 * fat
    name = (label.upper() + " " * 11)[:11]
    zero = buffer(CHUNK)
    one = buffer(512)

    def put(lba, b):
        # machine.SDCard answers False rather than raising; a plain
        # Python block device answers None
        if dev.writeblocks(lba, b) is False:
            raise OSError("the card refused a write (sector %d)" % lba)

    runs = ((0, 64), (start, 64), (f1, 2 * fat), (data, spc))
    total = sum([n for _, n in runs]) + 10
    done = 0
    for lba, n in runs:
        end = lba + n
        while lba < end:
            k = min(CHUNK // 512, end - lba)
            put(lba, zero[:k * 512])
            lba += k
            done += k
            yield done, total

    def sector(lba, parts):
        for i in range(512):
            one[i] = 0
        for at, b in parts:
            one[at:at + len(b)] = b
        put(lba, one)

    sig = (510, b"\x55\xaa")
    for f in (f1, f1 + fat):         # media byte, end marks, the root's chain
        sector(f, [(0, struct.pack("<III", 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF))])
    sector(data, [(0, name.encode() + b"\x08")])           # the volume's name
    boot = [(0, b"\xeb\x58\x90MSDOS5.0"),
            (11, struct.pack("<HBHBHHBHHHII", 512, spc, L["rsvd"], 2, 0, 0,
                             0xF8, 0, 63, 255, start, L["size"])),
            (36, struct.pack("<IHHIHH", fat, 0, 0, 2, 1, 6)),
            (64, b"\x80\x00\x29" + struct.pack("<I", serial)
             + name.encode() + b"FAT32   "), sig]
    info = [(0, b"RRaA"), (484, b"rrAa" + struct.pack("<II", L["clusters"] - 1, 3)),
            sig]
    for base in (start + 6, start):  # the backup first
        sector(base + 1, info)
        sector(base + 2, [sig])
        sector(base, boot)
        yield done, total
    sector(0, [(440, struct.pack("<I", serial ^ 0x5A5A5A5A)),
               (446, b"\x00\xfe\xff\xff\x0c\xfe\xff\xff"
                + struct.pack("<II", start, L["size"])), sig])
    yield total, total


def _raw():
    """The card as a block device, mounted or not, readable or not."""
    import machine
    try:
        import c_sd
        c_sd.power(True)
    except ImportError:
        c_sd = None
    for w, f in ((WIDTH, FREQ), (WIDTH, FREQ // 2), (1, FREQ // 2), (1, 400_000)):
        card = None
        try:
            card = machine.SDCard(slot=SLOT, width=w, freq=f)
            if card.readblocks(0, buffer(512)):
                if c_sd is not None and hasattr(c_sd, "drive"):
                    c_sd.drive()     # see mount(): after the first I/O
                return card
        except OSError:
            pass
        if card is not None:
            try:
                card.deinit()
            except Exception:        # noqa: BLE001 -- teardown must not raise
                pass
    raise OSError("no SD card answered")


def _format_task(done):
    card = None
    err = None
    try:
        card = _raw()
        blocks = card.ioctl(4, 0)
        for n, total in format_steps(card, blocks):
            _fmt["pct"] = n * 100 // total
            yield
    except Exception as e:           # noqa: BLE001 -- it is the answer
        err = "%s" % e
    if card is not None:
        try:
            card.deinit()
        except Exception:            # noqa: BLE001
            pass
    _fmt["on"] = False
    try:
        mount()
    except Exception as e:           # noqa: BLE001
        if err is None:
            err = "formatted, but would not mount: %s" % e
    _fmt["error"] = err
    if done is not None:
        done(err)


def format(done=None):
    """ERASE the card and make it a blank FAT32 called TULIP, with no
    question asked -- the caller asks. Returns at once; the work is a
    chunk a frame, format_state() is how far it has got, and `done(error)`
    is called at the end with None or a sentence."""
    import fs
    import task
    if sys.platform in ("linux", "darwin", "webassembly", "win32"):
        raise OSError("there is no SD card slot on this machine")
    if _fmt["on"]:
        raise OSError("the card is already being formatted")
    try:
        import usbdisk
        shared = usbdisk.any_shared()
    except ImportError:
        shared = False
    if shared:
        raise OSError("the card is on your computer: unshare it first")
    try:
        here = os.getcwd()
    except OSError:
        here = MOUNT
    if here == MOUNT or here.startswith(MOUNT + "/"):
        os.chdir(fs.root())          # the cwd may not stand on what is going
    umount()
    _fmt["on"], _fmt["pct"], _fmt["error"] = True, 0, None
    task.run(_format_task(done))
