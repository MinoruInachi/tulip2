# nofrendo, vendored

The NES emulator behind tulip2's `nes` app. Vendored rather than submoduled
because it is a 2000-vintage tree that has been forked a hundred times and has
no upstream to track — what we took is itself a port.

## Where it came from

    https://github.com/giltal/RetroESP32-P4        components/nofrendo/

which is an ESP32-P4 port of the Odroid-Go port of **Nofrendo, (c) 1998-2000
Matthew Conte**.

## Licence — read this before shipping

Nofrendo is **LGPL v2** ("version 2 of the GNU Library General Public
License"), per the header on every file. That is *not* the MIT the
RetroESP32-P4 wrapper repo declares — the wrapper's licence covers the wrapper,
not this component.

**tulip2 itself is MIT** (see the LICENSE at the repo root), and that makes
this the one component whose terms differ from the project's. LGPL linked
statically into a firmware image is the awkward case: it wants the recipient
to be able to relink — which for a flashed `.bin` means shipping the object
files or an equivalent, not just the source. Nothing here decides that
question; it is flagged so that whoever does decide it knows this code is in
the build.

The good news is that it is CONTAINED and easy to take back out: the `nes` app
is the only thing that pulls it in, it is one entry in
`bindings/tulip_manifest.py`, and the source list is a handful of lines in
`micropython.cmake` and `bindings/tulip2/micropython.mk`. A build without the
NES has no LGPL in it at all.

## What we changed

Kept deliberately small, and every change is marked `TULIP:` in the source.

**The loop was split.** `nes_emulate()` was a `while (!poweroff)` that only
returned when the console powered off, with frame pacing and an fps `printf`
inside it. tulip2's host owns the loop (CLAUDE.md, "The host owns the loop"),
so `nes/nes.c` now has `nes_emulate_start()` and `nes_emulate_frame()` — the
old body, above and inside the while respectively. `nes_emulate()` is gone;
nothing we build called it.

**ESP-IDF reaches became one header.** The tree included `<esp_attr.h>` from
three core files. `include/nofrendo_compat.h` answers `IRAM_ATTR` /
`EXT_RAM_BSS_ATTR` and friends on every target and defers to the real header
under `ESP_PLATFORM`. `nes/nes.c` also lost `esp_timer.h`, `esp_system.h` and
`odroid_input.h`, which existed only for the fps line the loop split removed.

**Two real bugs fixed at source rather than warned away.** `nes/nes_mmc.c` and
`sndhrdw/nes_apu.c` call `malloc` and `free` without declaring them — legal in
1998, an *error* under C99 and later. Both now include `<stdlib.h>`. The
upstream CMakeLists suppressed twenty-odd warning classes to get around this
and its like; tulip2 relaxes five, none of which can hide a defect (unused
locals, pointer/int casts, an unknown pragma). See the note over
`MAC_CFLAGS_EXTRA` in the top Makefile.

## What we did not take

These are absent from the tree, not merely unbuilt — a vendored file that does
not compile is a trap for whoever adds it to the build next. Pull them from the
upstream URL above if you want them.

| dropped | why |
|---|---|
| `esp32/osd.c`, `esp32/video_audio.c`, `esp32/joystick.c` | the platform layer. `drivers/nes_host.c` is tulip2's replacement |
| `nofrendo_run.c` | an SD-card ROM loader and a launcher hand-off |
| `nofrendo.c` | owns `main()` and a cart-swapping loop |
| `gui.c`, `gui_elem.c`, `intro.c`, `pcx.c` | an on-screen debug GUI drawn into the emulator's own bitmap |
| `event.c` | a key-to-action table for a keyboard we do not have, and the only caller of the GUI toggles and the save-state slots |
| `nes/nesstate.c`, `libsnss/` | SNSS save states, written straight to an Odroid SD card |
| `cpu/dis6502.c` | a 6502 disassembler nothing calls |

The handful of symbols those files supplied that the remaining ones still
reference (`gui_pal`, `gui_sendmsg`, `forceConsoleReset`, `load_sram`,
`main_quit`, …) are defined in `drivers/nes_host.c`, in one block, with a note
saying which file each came from.

**Save states are the one feature genuinely lost**, and only because the
vendored implementation is an SD-card path rather than anything about the NES.
Doing them properly here means writing through `python/appdata.py`.

The headers under `include/` are all still present, including those belonging
to dropped files — they are harmless, and several (`gui.h`, `nesstate.h`) are
still included by files we do build.

## Sound

Not wired. The APU is compiled and clocked — some carts take their IRQ from it,
so dropping it would change emulation and not just silence — but nothing drains
it and `osd_setsound` discards the callback. Wiring it means an AMY sink and a
rate conversion; see the head of `drivers/nes_host.c`.
