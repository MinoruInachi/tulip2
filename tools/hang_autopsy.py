#!/usr/bin/env python3
"""Hang autopsy for a wedged tulip5 board. DON'T press the RST button —
that fully resets the USB-Serial-JTAG, so the host is detached exactly
when the ROM prints its `Core0/1 Saved PC` banner and the evidence is
lost. This script resets the chip over RTS instead (the USB session
survives), captures the banner, and decodes where each core was stuck.

    tools/hang_autopsy.py /dev/cu.usbmodemXXXX [path/to/micropython.elf]

The Saved PCs are where each core was executing at reset: for a hang
with the MP task blocked in C (serial dead, Ctrl-C ignored), core 0/1's
PC usually names the blocking wait directly.
"""
import glob
import subprocess
import sys
import time

import serial


def a2l(elf, addrs):
    tools = sorted(glob.glob(
        "%s/.espressif/tools/riscv32-esp-elf/*/riscv32-esp-elf/bin/"
        "riscv32-esp-elf-addr2line" % glob.os.path.expanduser("~")))
    if not tools or not elf:
        print("addr2line yourself: riscv32-esp-elf-addr2line -pfiaC -e "
              "<elf> " + " ".join(addrs))
        return
    out = subprocess.run([tools[-1], "-pfiaC", "-e", elf] + addrs,
                         capture_output=True, text=True)
    print(out.stdout)


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "/dev/cu.usbmodem21234401"
    elf = sys.argv[2] if len(sys.argv) > 2 else \
        "micropython/ports/esp32/build-TULIP_P4X/micropython.elf"
    s = serial.Serial(port, 115200, timeout=0.2)
    time.sleep(0.3)
    s.reset_input_buffer()
    # esptool-style RTS reset: chip restarts, USB session survives
    s.dtr = False
    s.rts = True
    time.sleep(0.2)
    s.rts = False
    buf = ""
    end = time.time() + 15
    while time.time() < end:
        c = s.read(4096)
        if c:
            t = c.decode("utf-8", "replace")
            buf += t
            sys.stdout.write(t)
            sys.stdout.flush()
        if "Welcome" in buf:
            break
    s.close()
    pcs = []
    for line in buf.splitlines():
        if "Saved PC" in line:
            pcs.append(line.split(":")[-1].strip())
    if pcs:
        print("\n--- decoding Saved PCs ---")
        a2l(elf, pcs)
    else:
        print("\nno Saved PC lines captured — was the board already reset?")


if __name__ == "__main__":
    main()
