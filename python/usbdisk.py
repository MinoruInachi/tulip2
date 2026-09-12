"""The flash drawer and the SD card as disks on a computer -- the USB
gadget's MSC class (drivers/usb_gadget.c), from the Python side.

    usbdisk.share()          # the flash: goes to the computer
    usbdisk.share("sd")      # the card
    usbdisk.unshare()        # ...and back, or eject it on the computer
    usbdisk.convert()        # ONCE: LittleFS -> FAT, files carried across

ONE WRITER, AND IT IS THE COMPUTER. A FAT with two filesystems writing
it -- the computer's and this machine's -- is corrupt by the second
allocation, because neither knows what the other just claimed. So while
the flash is shared it stays mounted here READ-ONLY (CircuitPython's
bargain): everything in the drawer can still be imported, listed and
run, and nothing here can write it. A save from an app, the editor or
`prefs.save()` fails with EROFS until the computer ejects the disk (or
`unshare`), which mounts it back read-write -- the host's eject is a
latch in C that `poll()` reads from the host tick.

AND WHAT THE COMPUTER WRITES SHOWS UP HERE without an eject. FatFS
caches the FAT and directory sectors it last read, so a file the Mac
just saved is invisible to `ls` until the mount is refreshed; C counts
the blocks the host writes (`msc_state()`'s fifth element), and once
that count has been still for QUIET_MS after moving, `poll()` unmounts
and remounts the drawer read-only, keeping the cwd. A read that lands
INSIDE a burst can see a half-written file -- the Mac writes the data
clusters, then the FAT, then the directory entry -- and that is the
price of not waiting for an eject; the refresh after the burst is a
consistent view. The card gets the same treatment through a different
door: its driver belongs to the gadget's side while it is shared (a
card cannot be open to two drivers at once), so /sd is mounted here
over `c_usb.sd_bdev()`, a read-only block device that reads through the
gadget's copy of the card under a lock the USB task's own callbacks
take too.

THE FLASH HAS TO BE FAT, AND IT IS, BY POLICY -- tulip5's, not
MicroPython's. MicroPython's frozen inisetup formats a blank `vfs`
partition as LittleFS2 on the first boot, which no computer mounts, and
picks that by the partition's LABEL (`ffat` would get FAT, but opened
with 512-byte blocks, which is a read-modify-write of every flash
sector for ever). So the board's main.py calls `fat_by_default()`
before `import tulip`: a drawer that is LittleFS and FRESH -- nothing
in it but inisetup's own boot.py -- is reformatted FAT with 4 KiB
sectors, the partition's own block size and what the MSC side reports,
so a write is one erase-and-program. Once, on a board's first boot,
with nothing to lose.

A LittleFS drawer WITH THINGS IN IT is left alone at boot (a power cut
mid-reformat is somebody's songs), and `share()` refuses it with the
reason. `convert()` is the one-time reformat for that board: every
file read into RAM (32 MB of PSRAM against a 5 MiB partition), the
partition formatted FAT, every file written back, the mount refreshed.
It refuses to run on a FAT already, prints what it is about to do, and
is never called by anything but a person -- or fat_by_default, on a
drawer with nothing to carry.

What FAT costs against LittleFS on raw flash, so it is a known trade:
no wear levelling under it (MicroPython's Partition is a bare block
device, so the FAT table's sectors take every allocation's erase --
decades at a few files a day), and a write is not atomic (a power cut
mid-write can lose the file being written). What it buys is the whole
point: any computer mounts it.
"""
import os

import c_usb
import vfs

FLASH, SD = 0, 1
_NAMES = {FLASH: "flash", SD: "sd"}


def _bdev():
    from flashbdev import bdev       # MicroPython's own: the vfs Partition
    return bdev


def fs_type():
    """What is on the flash partition: "fat", "lfs2" or "?" -- read off
    the raw partition, so it answers with the drawer mounted or not."""
    b = bytearray(4096)
    _bdev().readblocks(0, b)
    if b[8:16] == b"littlefs":
        return "lfs2"
    if b[510] == 0x55 and b[511] == 0xAA:
        return "fat"
    return "?"


def _lun(what):
    if what in (FLASH, "flash", None):
        return FLASH
    if what in (SD, "sd"):
        return SD
    raise ValueError("share what? 'flash' or 'sd'")


_shared = {FLASH: False, SD: False}

# the host's writes per disk, watched by poll(): [blocks seen, ticks_ms
# of the last change, a refresh owed]
QUIET_MS = 500
_host = {FLASH: [0, 0, False], SD: [0, 0, False]}
SD_MOUNT = "/sd"


def any_shared():
    """Is either disk on the computer right now? One bool, no allocation
    -- the task bar asks every frame."""
    return _shared[FLASH] or _shared[SD]


def _mount_ro(lun=FLASH):
    """The volume, mounted read-only over the same medium the gadget is
    writing -- the flash partition, or the card through the gadget's
    own driver (c_usb.sd_bdev()); the cwd survives so a `cd` somewhere
    is not undone."""
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = None
    at = "/" if lun == FLASH else SD_MOUNT
    try:
        vfs.umount(at)
    except OSError:
        pass
    if lun == FLASH:
        vfs.mount(_bdev(), at, readonly=True)
    else:
        vfs.mount(vfs.VfsFat(c_usb.sd_bdev()), at, readonly=True)
    import fs
    try:
        os.chdir(cwd or fs.root())
    except OSError:
        os.chdir(fs.root())


def _arm(lun):
    """Start watching the host's writes to this disk from now."""
    st = c_usb.msc_state()
    _host[lun][0] = st[lun][4] if len(st) > lun and len(st[lun]) > 4 else 0
    _host[lun][2] = False


def share(what="flash"):
    """Hand a volume to the computer. Raises if it cannot be. The flash
    stays readable here (read-only) while it is away."""
    lun = _lun(what)
    if _shared[lun]:
        return
    # the interface has to be on the port before a medium can go behind
    # it: with the Devices tab's "Mount your Tulip disks on your
    # computer" off there is no drive for the computer to see, and
    # unmounting the drawer would only take it away from here
    try:
        cfg = c_usb.config()
    except Exception:
        cfg = {}
    if cfg and not cfg.get("msc"):
        raise OSError("the disks are switched off on the port: turn on "
                      "'Mount your Tulip disks on your computer' in "
                      "settings > Devices and save")
    if lun == FLASH:
        t = fs_type()
        if t != "fat":
            raise OSError("the flash is %s, which a computer cannot mount; "
                          "usbdisk.convert() reformats it FAT (files kept)"
                          % t)
        import fs
        fs.sync()
        vfs.umount("/")
        if not c_usb.msc(FLASH, True):
            vfs.mount(_bdev(), "/")
            os.chdir(fs.root())
            raise OSError("the gadget has no MSC class (USB= at build time)")
        _mount_ro(FLASH)
        _arm(FLASH)
    else:
        import sd
        sd.umount()                  # deinits its SDCard and powers the rail off
        try:
            import c_sd
            c_sd.power(True)         # ...so bring the rail back for our own init
        except ImportError:
            pass
        if not c_usb.msc(SD, True):
            _remount(SD)
            raise OSError("no SD card answered (or no MSC class in this build)")
        try:
            _mount_ro(SD)            # /sd stays readable, through the gadget's card
        except OSError as e:
            print("usbdisk: the card is shared but not readable here: %s" % e)
        _arm(SD)
    _shared[lun] = True


def _remount(lun):
    if lun == FLASH:
        try:
            vfs.umount("/")          # the read-only mount, if it is up
        except OSError:
            pass
        vfs.mount(_bdev(), "/")
        import fs
        os.chdir(fs.root())
    else:
        try:
            vfs.umount(SD_MOUNT)     # the read-only mount over C's card
        except OSError:
            pass
        c_usb.msc(SD, False)         # C's card and host go down first
        import sd
        try:
            sd.mount()
        except OSError:
            pass                     # no card any more: nothing to mount


def unshare(what="flash"):
    """Take a volume back. Safe to call when it was never shared."""
    lun = _lun(what)
    if lun == FLASH:
        c_usb.msc(FLASH, False)
    if _shared[lun]:
        _remount(lun)
    _shared[lun] = False


def shared():
    """Which volumes the computer holds right now: a tuple of names."""
    return tuple(_NAMES[l] for l in (FLASH, SD) if _shared[l])


def poll():
    """From the host tick: a volume the computer ejected (or lost with
    the cable) is mounted back here, and a flash the computer has just
    WRITTEN is re-read once the writes stop (QUIET_MS), so the drawer
    shows the file it saved. Returns the names it took back."""
    if not (_shared[FLASH] or _shared[SD]):
        return ()
    back = []
    st = c_usb.msc_state()
    for lun in (FLASH, SD):
        if lun < len(st) and _shared[lun] and st[lun][1]:
            unshare(lun)
            back.append(_NAMES[lun])
    import time
    now = time.ticks_ms()
    for lun in (FLASH, SD):
        if not (_shared[lun] and len(st) > lun and len(st[lun]) > 4):
            continue
        h = _host[lun]
        n = st[lun][4]
        if n != h[0]:
            h[0], h[1], h[2] = n, now, True
        elif h[2] and time.ticks_diff(now, h[1]) >= QUIET_MS:
            h[2] = False
            try:
                _mount_ro(lun)
            except OSError as e:
                print("usbdisk: could not re-read the %s: %s" % (_NAMES[lun], e))
    return tuple(back)


def convert():
    """LittleFS -> FAT, once, with the files carried across in RAM.
    Prints what it did; raises rather than half-doing it."""
    t = fs_type()
    if t == "fat":
        print("the flash is FAT already")
        return 0
    if t != "lfs2":
        raise OSError("the flash is neither LittleFS nor FAT; not touching it")
    if _shared[FLASH]:
        raise OSError("unshare the flash first")
    files, dirs = {}, []
    acc = [0]                        # bytes carried; a list so walk can add

    # a mounted card is a folder under / that is NOT the flash: carrying
    # it into RAM and writing it back onto the flash would be exactly
    # the wrong thing, so its mount point is stepped over
    skip = ()
    try:
        import sd
        if sd._path:
            skip = (sd._path.rstrip("/"),)
    except ImportError:
        pass

    def walk(d):
        for e in os.ilistdir(d):
            name, kind = e[0], e[1]
            p = d + name if d.endswith("/") else d + "/" + name
            if p in skip:
                continue
            if kind == 0x4000:
                dirs.append(p)
                walk(p)
            else:
                with open(p, "rb") as f:
                    files[p] = f.read()
                acc[0] += len(files[p])

    walk("/")
    total = acc[0]
    print("carrying %d files in %d folders, %d bytes, into RAM" % (len(files), len(dirs), total))
    import fs
    fs.sync()
    vfs.umount("/")
    try:
        _mkfat()
    except Exception as e:       # noqa: BLE001 -- say so, then leave it FAT
        print("format failed (%r); the flash is now FAT and EMPTY" % e)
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
    print("done: the flash is FAT, %d files back" % len(files))
    return len(files)


LABEL = "TULIP"                  # what the volume is called on the computer


def _mkfat():
    """Format the (unmounted) partition FAT, label it, mount it at /."""
    bdev = _bdev()
    vfs.VfsFat.mkfs(bdev)
    _set_label(bdev, LABEL)
    vfs.mount(vfs.VfsFat(bdev), "/")


def _set_label(bdev, label):
    """The volume's name, written into the boot sector's label field
    (bytes 43..53 of a FAT12/16 BPB) on the UNMOUNTED partition. This
    build's VfsFat has no `label` (MICROPY_FATFS_USE_LABEL is off), and
    mkfs leaves "NO NAME", which is what the computer would call it."""
    b = bytearray(4096)
    bdev.readblocks(0, b)
    if b[510] != 0x55 or b[511] != 0xAA:
        return
    b[43:54] = ("%-11s" % label[:11]).encode()
    bdev.writeblocks(0, b)


def fresh():
    """A drawer with nothing in it worth keeping: empty, or holding only
    the boot.py MicroPython's inisetup writes on the first boot."""
    try:
        names = [e[0] for e in os.ilistdir("/")]
    except OSError:
        return False
    return all(n in ("boot.py",) for n in names)


def fat_by_default():
    """Called from the board's main.py before Tulip boots: a fresh
    LittleFS drawer becomes FAT. Anything else is left exactly as it
    is. Returns True if it reformatted."""
    if fs_type() != "lfs2" or not fresh():
        return False
    vfs.umount("/")
    _mkfat()
    print("flash: fresh drawer formatted FAT")
    return True
