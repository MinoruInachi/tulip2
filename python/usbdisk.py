"""The SD card as a disk on a computer -- the USB gadget's MSC class
(drivers/usb_gadget.c), from the Python side.

    usbdisk.share()          # the card goes to the computer
    usbdisk.unshare()        # ...and back, or eject it on the computer
    usbdisk.convert()        # ONCE: a FAT flash drawer -> LittleFS, files kept

ONE WRITER, AND IT IS THE COMPUTER. A FAT with two filesystems writing
it -- the computer's and this machine's -- is corrupt by the second
allocation, because neither knows what the other just claimed. So
while the card is shared it stays mounted here READ-ONLY
(CircuitPython's bargain): /sd can still be listed, imported from and
read, and nothing here can write it. The card's driver belongs to the
gadget's side while it is shared (a card cannot be open to two drivers
at once), so /sd is mounted over `c_usb.sd_bdev()`, a read-only block
device that reads through the gadget's copy of the card under a lock
the USB task's own callbacks take too. The host's eject is a latch in
C that `poll()` reads from the host tick, and it mounts the card back
read-write.

AND WHAT THE COMPUTER WRITES SHOWS UP HERE without an eject. FatFS
caches the FAT and directory sectors it last read, so a file the Mac
just saved is invisible to `ls` until the mount is refreshed; C counts
the blocks the host writes (`msc_state()`'s fifth element), and once
that count has been still for QUIET_MS after moving, `poll()` remounts
/sd read-only, keeping the cwd. A read that lands INSIDE a burst can
see a half-written file, and that is the price of not waiting for an
eject; the refresh after the burst is a consistent view.

THE FLASH DRAWER IS NOT A DISK, AND THAT IS THE POINT OF IT. It was, for
a fortnight: offering it meant formatting it FAT, and FAT on raw flash
rewrites its directory and allocation sectors IN PLACE -- a reset
between a sector's erase and its program leaves 4 KiB of 0xFF, and when
that sector is the root directory the drawer's settings and apps are
simply gone. It happened twice in an hour on 2026-09-22, each time a
World download tripping esp_hosted's SDIO reset. LittleFS -- what
MicroPython's own inisetup formats a blank `vfs` partition as -- commits
copy-on-write and mounts at its last good state after any crash, and
spreads its wear too. No computer mounts it, so the flash stays the
machine's and the card is what a computer gets: bigger, carried between
machines, and with a controller of its own handling power loss.

`convert()` is the one-time way back for a drawer formatted FAT in that
fortnight: every file read into RAM (32 MB of PSRAM against a 5 MiB
partition), the partition formatted LittleFS, every file written back.
It refuses to run on LittleFS already, prints what it is about to do,
and is only ever called by a person -- a power cut in the middle of it
is somebody's songs.
"""
import os

import c_usb
import vfs

SD_MOUNT = "/sd"
QUIET_MS = 500

_shared = [False]
# the host's writes, watched by poll(): [blocks seen, ticks_ms of the
# last change, a refresh owed]
_host = [0, 0, False]


def _bdev():
    from flashbdev import bdev       # MicroPython's own: the vfs Partition
    return bdev


def fs_type():
    """What is on the flash partition: "lfs2", "fat" or "?" -- read off
    the raw partition, so it answers with the drawer mounted or not."""
    b = bytearray(4096)
    _bdev().readblocks(0, b)
    if b[8:16] == b"littlefs":
        return "lfs2"
    if b[510] == 0x55 and b[511] == 0xAA:
        return "fat"
    return "?"


def _check(what):
    if what in (None, "sd", 1):
        return
    if what in ("flash", 0):
        raise OSError("the flash drawer is not shared over USB: it is "
                      "LittleFS so it survives a crash, and no computer "
                      "mounts that. Share the SD card instead")
    raise ValueError("share what? the SD card is the only disk")


def any_shared():
    """Is the card on the computer right now? One bool, no allocation
    -- the task bar asks every frame."""
    return _shared[0]


def shared():
    """Which volumes the computer holds right now: a tuple of names."""
    return ("sd",) if _shared[0] else ()


def _mount_ro():
    """/sd, mounted read-only over the gadget's own copy of the card;
    the cwd survives so a `cd` somewhere is not undone."""
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = None
    try:
        vfs.umount(SD_MOUNT)
    except OSError:
        pass
    vfs.mount(vfs.VfsFat(c_usb.sd_bdev()), SD_MOUNT, readonly=True)
    import fs
    try:
        os.chdir(cwd or fs.root())
    except OSError:
        os.chdir(fs.root())


def _arm():
    """Start watching the host's writes to the card from now."""
    st = c_usb.msc_state()
    _host[0] = st[4] if len(st) > 4 else 0
    _host[2] = False


def share(what=None):
    """Hand the SD card to the computer. Raises if it cannot be. /sd
    stays readable here (read-only) while it is away."""
    _check(what)
    if _shared[0]:
        return
    # the interface has to be on the port before a medium can go behind
    # it: with the Devices tab's "Mount your Tulip SD card on your
    # computer" off there is no drive for the computer to see, and
    # unmounting the card would only take it away from here
    try:
        cfg = c_usb.config()
    except Exception:
        cfg = {}
    if cfg and not cfg.get("msc"):
        raise OSError("the disk is switched off on the port: turn on "
                      "'Mount your Tulip SD card on your computer' in "
                      "settings > Devices and save")
    import sd
    if sd.formatting():
        raise OSError("the card is being formatted")
    sd.umount()                      # deinits its SDCard and powers the rail off
    try:
        import c_sd
        c_sd.power(True)             # ...so bring the rail back for our own init
    except ImportError:
        pass
    if not c_usb.msc(True):
        _remount()
        raise OSError("no SD card answered (or no MSC class in this build)")
    try:
        _mount_ro()                  # /sd stays readable, through the gadget's card
    except OSError as e:
        print("usbdisk: the card is shared but not readable here: %s" % e)
    _arm()
    _shared[0] = True


def _remount():
    try:
        vfs.umount(SD_MOUNT)         # the read-only mount over C's card
    except OSError:
        pass
    c_usb.msc(False)                 # C's card and host go down first
    import sd
    try:
        sd.mount()
    except OSError:
        pass                         # no card any more: nothing to mount


def unshare(what=None):
    """Take the card back. Safe to call when it was never shared."""
    _check(what)
    if _shared[0]:
        _remount()
    _shared[0] = False


def poll():
    """From the host tick: a card the computer ejected (or lost with
    the cable) is mounted back here, and a card the computer has just
    WRITTEN is re-read once the writes stop (QUIET_MS), so /sd shows
    the file it saved. Returns the names it took back."""
    if not _shared[0]:
        return ()
    st = c_usb.msc_state()
    if len(st) > 1 and st[1]:
        unshare()
        return ("sd",)
    if len(st) > 4:
        import time
        now = time.ticks_ms()
        n = st[4]
        if n != _host[0]:
            _host[0], _host[1], _host[2] = n, now, True
        elif _host[2] and time.ticks_diff(now, _host[1]) >= QUIET_MS:
            _host[2] = False
            try:
                _mount_ro()
            except OSError as e:
                print("usbdisk: could not re-read the card: %s" % e)
    return ()


def convert():
    """A FAT flash drawer -> LittleFS, once, with the files carried
    across in RAM. Prints what it did; raises rather than half-doing it."""
    t = fs_type()
    if t == "lfs2":
        print("the flash is LittleFS already")
        return 0
    if t != "fat":
        raise OSError("the flash is neither FAT nor LittleFS; not touching it")
    files, dirs = {}, []
    acc = [0]                        # bytes carried; a list so walk can add

    # a mounted card is a folder under / that is NOT the flash: carrying
    # it into RAM and writing it back onto the flash would be exactly
    # the wrong thing, so its mount point is stepped over
    skip = (SD_MOUNT,)
    try:
        import sd
        if sd._path:
            skip = (sd._path.rstrip("/"),)
    except ImportError:
        pass

    def walk(d):
        it = os.ilistdir(d)
        while True:
            try:
                e = next(it)
            except StopIteration:
                break
            except UnicodeError:
                continue             # a garbled entry: nothing to carry
            name, kind = e[0], e[1]
            p = d + name if d.endswith("/") else d + "/" + name
            if p in skip:
                continue
            if kind == 0x4000:
                dirs.append(p)
                walk(p)
            else:
                try:
                    with open(p, "rb") as f:
                        files[p] = f.read()
                except OSError as ex:
                    print("  skipping %s: %s" % (p, ex))
                    continue
                acc[0] += len(files[p])

    walk("/")
    print("carrying %d files in %d folders, %d bytes, into RAM"
          % (len(files), len(dirs), acc[0]))
    import fs
    fs.sync()
    vfs.umount("/")
    bdev = _bdev()
    try:
        vfs.VfsLfs2.mkfs(bdev)
        vfs.mount(vfs.VfsLfs2(bdev), "/")
    except Exception as e:       # noqa: BLE001 -- say so, then leave it
        print("format failed (%r); the drawer is not mounted" % e)
        raise
    for d in sorted(dirs):
        try:
            os.mkdir(d)
        except OSError:
            pass
    for p in sorted(files):
        with open(p, "wb") as f:
            f.write(files[p])
    os.chdir(fs.root())
    print("done: the flash is LittleFS, %d files back" % len(files))
    return len(files)
