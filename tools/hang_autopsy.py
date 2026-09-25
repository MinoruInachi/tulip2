#!/usr/bin/env python3
"""Hang autopsy for a wedged tulip2 board. DON'T press the RST button —
that fully resets the USB-Serial-JTAG, so the host is detached exactly
when the ROM prints its `Core0/1 Saved PC` banner and the evidence is
lost. This script resets the chip over RTS instead (the USB session
survives), captures the banner, and decodes where each core was stuck.

    tools/hang_autopsy.py /dev/cu.usbmodemXXXX [path/to/micropython.elf]

Pure stdlib — no pyserial needed (termios + ioctl drive the port).

Reading the result:
- Both PCs at esp_cpu_wait_for_intr = both cores were IDLE: no task was
  spinning; the wedge is a task BLOCKED forever on a wait (semaphore /
  queue) that never completes. The main suspect list is short: vsync
  waits, audio queue waits.
- A PC inside real code names the spin/wait site directly.
"""
import fcntl
import glob
import os
import select
import subprocess
import sys
import termios
import time

# modem-control ioctls (macOS/BSD + Linux share these numbers via termios)
TIOCMBIS = getattr(termios, "TIOCMBIS", 0x8004746C)
TIOCMBIC = getattr(termios, "TIOCMBIC", 0x8004746B)
TIOCM_DTR = 0x002
TIOCM_RTS = 0x004


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    # raw 115200 8N1
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def set_bit(fd, bit, on):
    fcntl.ioctl(fd, TIOCMBIS if on else TIOCMBIC,
                bit.to_bytes(4, sys.byteorder))


def a2l(elf, addrs):
    tools = sorted(glob.glob(os.path.expanduser(
        "~/.espressif/tools/riscv32-esp-elf/*/riscv32-esp-elf/bin/"
        "riscv32-esp-elf-addr2line")))
    if not tools or not os.path.exists(elf):
        print("addr2line yourself: riscv32-esp-elf-addr2line -pfiaC -e "
              "<elf> " + " ".join(addrs))
        return
    out = subprocess.run([tools[-1], "-pfiaC", "-e", elf] + addrs,
                         capture_output=True, text=True)
    print(out.stdout)
    if "esp_cpu_wait_for_intr" in out.stdout:
        print("(both cores idle = a task is blocked forever on a wait,"
              " not spinning — vsync/queue waits are the usual suspects)")


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "/dev/cu.usbmodem21234401"
    elf = sys.argv[2] if len(sys.argv) > 2 else \
        "micropython/ports/esp32/build-TULIP_P4X/micropython.elf"
    fd = open_port(port)
    # esptool-style RTS reset: chip restarts, USB session survives
    set_bit(fd, TIOCM_DTR, False)
    set_bit(fd, TIOCM_RTS, True)
    time.sleep(0.2)
    set_bit(fd, TIOCM_RTS, False)
    buf = ""
    end = time.time() + 15
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if chunk:
                text = chunk.decode("utf-8", "replace")
                buf += text
                sys.stdout.write(text)
                sys.stdout.flush()
        if "Welcome" in buf:
            break
    os.close(fd)
    pcs = [line.split(":")[-1].strip()
           for line in buf.splitlines() if "Saved PC" in line]
    if pcs:
        print("\n--- decoding Saved PCs ---")
        a2l(elf, pcs)
    else:
        print("\nno Saved PC lines captured — was the board already reset?")


if __name__ == "__main__":
    main()
