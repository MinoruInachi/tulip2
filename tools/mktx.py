#!/usr/bin/env python3
"""mktx.py -- build an EXCLUSIVE APP for Tulip 2 (docs/exec_design.md).

    python3 tools/mktx.py game.c more.c -o game.tx
    python3 tools/mktx.py game.c -o game.tx -Os -DFAST     (flags it does
                                 not know go to the compiler)

Compiles C with the RISC-V compiler ESP-IDF installs (run IDF's
export.sh first, or pass --cc) into a `.tx` file: the program a Tulip
loads and hands the whole machine to. The program includes
drivers/tulip_bios.h and defines

    int tx_main(const tulip_bios_t *b);

and calls nothing but that table. No libc is linked: it is freestanding
C, with libgcc for the arithmetic the compiler cannot open-code.

THE FILE. Little-endian:

    0   "TTX1"
    4   u16 BIOS major, u16 BIOS minor the program was built against
    8   u32 image bytes that follow the header
    12  u32 memory the program needs (image plus zeroed data)
    16  u32 entry point, an offset into the image
    20  u32 number of relocations
    24  u32 flags: the low byte is the screen scale the program asked
        for with TULIP_TX_SCALE(n), 0 or 1 for the whole screen
    28  u32 CRC-32 of everything after the header
    32  the image
    ..  one u32 per relocation: an offset into the image of a word to
        add the load address to

The relocations are the linker's R_RISCV_RELATIVE entries and nothing
else: position-independent code reaches everything pc-relative except
a pointer stored in data, and those words are the list. Anything else
in the ELF's relocation table is a program this format cannot carry,
and is refused by name rather than loaded wrong.
"""

import argparse
import binascii
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAGIC = b"TTX1"
R_RISCV_RELATIVE = 3


def bios_version():
    """(major, minor) out of the header the program is compiled against."""
    major = minor = None
    for line in open(os.path.join(ROOT, "drivers", "tulip_bios.h")):
        p = line.split()
        if len(p) == 3 and p[0] == "#define":
            if p[1] == "TULIP_BIOS_MAJOR":
                major = int(p[2])
            elif p[1] == "TULIP_BIOS_MINOR":
                minor = int(p[2])
    if major is None or minor is None:
        sys.exit("mktx: no BIOS version in drivers/tulip_bios.h")
    return major, minor


def compile_elf(cc, sources, out, extra):
    cmd = [cc, "-march=rv32imafc_zicsr_zifencei", "-mabi=ilp32f", "-O2",
           "-ffreestanding", "-fno-builtin", "-nostdlib", "-fPIE",
           "-fvisibility=hidden", "-Wall", "-DTX_MAIN=tx_main", "-DTULIP_TX=1",
           "-I" + os.path.join(ROOT, "drivers"),
           "-Wl,-T," + os.path.join(HERE, "tx", "tx.ld"),
           "-Wl,-pie", "-Wl,--no-dynamic-linker", "-Wl,--no-relax",
           "-Wl,--no-warn-rwx-segments", "-o", out]
    cmd += extra + sources + ["-lgcc"]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        sys.exit(r.returncode)


def read_elf(path):
    """-> (image bytes, memory size, entry, [relocation offsets])"""
    d = open(path, "rb").read()
    if d[:4] != b"\x7fELF" or d[4] != 1 or d[5] != 1:
        sys.exit("mktx: not a 32-bit little-endian ELF")
    (e_entry, e_phoff, e_shoff) = struct.unpack_from("<III", d, 24)
    (e_phentsize, e_phnum, e_shentsize, e_shnum) = struct.unpack_from("<HHHH", d, 42)

    image = bytearray()
    mem = 0
    for i in range(e_phnum):
        (p_type, p_off, p_vaddr, _pa, p_filesz, p_memsz) = struct.unpack_from(
            "<IIIIII", d, e_phoff + i * e_phentsize)
        if p_type != 1:                         # PT_LOAD
            continue
        if len(image) < p_vaddr + p_filesz:
            image.extend(bytes(p_vaddr + p_filesz - len(image)))
        image[p_vaddr:p_vaddr + p_filesz] = d[p_off:p_off + p_filesz]
        mem = max(mem, p_vaddr + p_memsz)
    if not image:
        sys.exit("mktx: nothing to load in the ELF")

    relocs = []
    for i in range(e_shnum):
        (_name, sh_type, _flags, _addr, sh_off, sh_size) = struct.unpack_from(
            "<IIIIII", d, e_shoff + i * e_shentsize)
        if sh_type != 4:                        # SHT_RELA
            continue
        for o in range(sh_off, sh_off + sh_size, 12):
            (r_off, r_info, r_addend) = struct.unpack_from("<IIi", d, o)
            kind = r_info & 0xff
            if kind == 0:
                continue
            if kind != R_RISCV_RELATIVE:
                sys.exit("mktx: relocation type %d at 0x%x is not one a .tx "
                         "can carry (is something left undefined, or not "
                         "built -fPIE?)" % (kind, r_off))
            if r_off + 4 > len(image) or not 0 <= r_addend <= mem:
                sys.exit("mktx: relocation at 0x%x is out of the image" % r_off)
            struct.pack_into("<I", image, r_off, r_addend)
            relocs.append(r_off)
    if not 0 <= e_entry < len(image):
        sys.exit("mktx: no tx_main in the program")
    while len(image) % 4:
        image.append(0)
    return bytes(image), max(mem, len(image)), e_entry, sorted(relocs)


def asked_scale(cc, elf):
    """The n of the program's TULIP_TX_SCALE(n), or 0. The macro makes an
    absolute symbol, so the number is the symbol's value and costs the
    program no memory; nm is the tool that reads it back."""
    nm = cc[:-3] + "nm" if cc.endswith("gcc") else "riscv32-esp-elf-nm"
    try:
        r = subprocess.run([nm, elf], capture_output=True, text=True)
    except OSError:
        return 0
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) == 3 and p[2] == "tulip_tx_scale":
            return int(p[0], 16)
    return 0


def pack(image, mem, entry, relocs, flags=0):
    major, minor = bios_version()
    body = image + b"".join(struct.pack("<I", r) for r in relocs)
    head = MAGIC + struct.pack("<HHIIIIII", major, minor, len(image), mem,
                               entry, len(relocs), flags,
                               binascii.crc32(body) & 0xffffffff)
    return head + body


def main():
    ap = argparse.ArgumentParser(description="build a Tulip 2 exclusive app")
    ap.add_argument("sources", nargs="+")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--cc", default=os.environ.get("TX_CC", "riscv32-esp-elf-gcc"))
    ap.add_argument("--scale", type=int, default=None,
                    help="the screen scale to ask for, over the program's "
                         "own TULIP_TX_SCALE")
    ap.add_argument("--keep-elf", action="store_true",
                    help="leave the ELF beside the output, to disassemble")
    a, extra = ap.parse_known_args()        # anything else is the compiler's
    a.sources = [f for f in a.sources if f != "--"]
    if shutil.which(a.cc) is None:
        sys.exit("mktx: %s is not on the PATH -- run ESP-IDF's export.sh, "
                 "or pass --cc" % a.cc)
    out = a.out or os.path.splitext(a.sources[0])[0] + ".tx"
    extra = [f for f in extra if f != "--"]
    with tempfile.TemporaryDirectory() as tmp:
        elf = (os.path.splitext(out)[0] + ".elf") if a.keep_elf \
            else os.path.join(tmp, "p.elf")
        compile_elf(a.cc, a.sources, elf, extra)
        image, mem, entry, relocs = read_elf(elf)
        scale = a.scale if a.scale is not None else asked_scale(a.cc, elf)
    if not 0 <= scale <= 8:
        sys.exit("mktx: a scale is 1 to 8, not %d" % scale)
    open(out, "wb").write(pack(image, mem, entry, relocs, scale))
    print("%s: %d bytes of program, %d of memory, %d relocation%s, "
          "entry 0x%x%s" % (out, len(image), mem, len(relocs),
                            "" if len(relocs) == 1 else "s", entry,
                            ", scale %d" % scale if scale > 1 else ""))


if __name__ == "__main__":
    main()
