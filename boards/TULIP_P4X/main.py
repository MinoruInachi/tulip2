# The board boots straight into tulip mode on the panel. The serial
# console is a full second terminal while it runs; DOUBLE Ctrl-C bails
# to the raw REPL (Ctrl-D there soft-reboots back into tulip -- a plain
# `import tulip` is a no-op, the module is already in sys.modules); any
# import error falls through to the serial REPL instead of wedging.
#
# FAT BY DEFAULT, first. MicroPython's own first boot has just formatted
# a blank drawer as LittleFS, which no computer can mount; a FRESH one
# is turned into FAT here, before anything is written to it, so the USB
# gadget can hand it to a computer (python/usbdisk.py has the policy and
# what it costs). A drawer with files in it is left alone.
try:
    import usbdisk
    usbdisk.fat_by_default()
except Exception as e:    # noqa: BLE001 -- a policy must not stop the boot
    print("fat_by_default:", e)
import tulip
