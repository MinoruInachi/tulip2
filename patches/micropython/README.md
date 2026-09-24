# Patches to the pinned MicroPython

`micropython/` is a pinned submodule and nothing is ever committed
inside it. A fix tulip5 needs before upstream has it lives here as a
diff, and `make mpy-patches` (a prerequisite of mac, web, the device
builds and flashes, and iOS) puts it into the submodule's working tree
via `tools/apply_patches.sh`. That script skips a patch that is already
in and FAILS the build on one that no longer applies. That means the
pin moved or upstream took the fix: refresh the patch or delete it.

A patch's first line of business is to go upstream. When it lands and
the pin moves past it, delete it here.

| patch | what | upstream |
|---|---|---|
| `py-gc-split-heap-full-area-hint.patch` | gc_alloc marked a full split-heap area with its hint a QUARTER of the way into the allocation table (a byte index divided as if it were a block index), so every rescan re-walked three quarters of each full area. On the P4X under track: first allocation after a compose 0.79 -> 0.085 ms, allocation 4.6 -> 0.88 ms a frame. See CLAUDE.md, "MicroPython's allocator scanned a quarter-table". | not yet filed |
