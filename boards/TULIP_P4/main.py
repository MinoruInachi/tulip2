# The board boots straight into tulip mode on the panel. The serial
# console is a full second terminal while it runs; DOUBLE Ctrl-C bails
# to the raw REPL (Ctrl-D there soft-reboots back into tulip -- a plain
# `import tulip` is a no-op, the module is already in sys.modules); any
# import error falls through to the serial REPL instead of wedging.
#
# The drawer is LittleFS, MicroPython's own first-boot format, because it
# survives a crash mid-write and FAT on raw flash does not. One still on
# FAT (the fortnight tulip2 formatted it that way, for USB sharing) says
# so once on the serial port; usbdisk.convert() moves it, files kept --
# a person's call, never made here (python/usbdisk.py).
try:
    import usbdisk
    if usbdisk.fs_type() == "fat":
        print("flash: the drawer is FAT; usbdisk.convert() moves it to "
              "LittleFS (files kept)")
except Exception:    # noqa: BLE001 -- a note must not stop the boot
    pass
import tulip
