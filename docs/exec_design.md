# Exclusive apps: a design

Status: mostly built, 2026-12-21. Where a claim was read out of source
rather than run on a board, it says so.

| | |
|---|---|
| the BIOS table | `drivers/tulip_bios.h`, version 0.2: video, keys, pads, touch, AMY, time, memory, exit, log, samples in and out |
| takeover and return | `python/exclusive.py`, `drivers/exec.c`. Runs on the Mac build and on the Elecrow board |
| a program compiled in | `tulip.exclusive("demo")`, `drivers/exec_demo.c` |
| building a file | `python3 tools/mktx.py game.c -o game.tx`, with the ESP toolchain |
| loading a file | `tulip.exclusive("game.tx")`. Run on the board 2026-12-21: code goes to PSRAM and runs at full speed there. The low-power RAM that `MALLOC_CAP_EXEC` also hands out ran it 40 times slower and is refused (`drivers/exec_mem.h`) |
| ctrl-Q, and stopping a program that hangs | built; the forced stop is the board's alone |
| the real framebuffer | built: surfer's direct mode (`surf_direct_begin`, `surfer.direct`). The program is handed the panel's three buffers in turn and a frame costs no copy. Runs on the Mac build and the board. A full-screen CPU fill is 24 ms there, so `scale=` draws small and the hardware enlarges it (`surf_direct_scale`): the demo is 26 fps at full size, 54 at half |
| the program's own samples | `drivers/exec_audio.h`: a queue each way, not a callback, so nothing of the program's ever runs on the audio thread. What it writes is AMY's `AUDIO_EXT0/1` oscillators, on a bus of their own, so AMY can filter and mix it. Run on the Mac build and the Elecrow board; not yet in a browser |
| files, TULIP WORLD, the web | in the table, files and the store since 0.3 and `http_get` / `http_post` since 0.4: one folder a program, and everything on the network by ticket. `python/txcalls.py` answers them, `make test-tx` runs them. Tested on the Mac build, interpreted and native |
| MIDI, CV, gate | in the table since 0.5, straight to the C drivers (`drivers/exec_jacks.h`). Off the board the test patches outputs into inputs; on the Elecrow (2026-12-23), through patch cables: CV 1 within 14 mV from -5 to +5 V and seen in 2 to 4 ms, 20 gates booked 50 ms apart within 0.7 ms, TRS and USB MIDI right both ways. CV 2 was not patched |
| raw sockets | not in the table |
| the interpreter for desktop and web | first version, `drivers/exec_rv.h`: RV32IMAFC, every access checked. No thread: `c_exec.wait()` is the program running, which is what lets a browser step it a frame at a time (`exclusive.begin` / `pump`, driven from tulip.py's frame). The demo's `.tx` runs on the Mac build (46 fps headless) and in Chrome (about 30). Not built for Windows yet, and the compiled-in demo still needs a thread, so it does not run in a browser |
| TULIP WORLD's marking | a `.tx` gets its own tag and runs from the board (`apps/world.py`), decided by the file name |

The call is `tulip.exclusive()`, not the `tulip.exec()` this document
first proposed: a module attribute named `exec` shadows the builtin for
all of `tulip.py`, and the prompt is built on that builtin. Read
`tulip.exec` below as `tulip.exclusive`.

## Why

Tulip 2 should be the place people run their ideas, so that nobody has
to replace the firmware to try one. Replacing it costs the user their
apps, TULIP WORLD, and a reflash, and costs the author every driver we
already wrote. The more an app can do, the rarer that is.

Three tiers, each for what the one before it cannot do:

1. **A Python app.** `ui.App`, the Tulip APIs. Right for most things.
2. **C compiled on the Tulip.** `cc.load()`, `cc.effect()`, `cc.osc()`:
   a pixel loop, an audio effect or an oscillator in C, inside a Python
   app. See [c_cc.md](c_cc.md).
3. **An exclusive app.** A C program built on a computer with the ESP
   toolchain, loaded from a file, that takes the whole machine until it
   exits. This document.

The model for tier 3 is a DOS game started from Windows: the desktop
stops, the program owns the screen, the sound and the inputs, it talks
to a small BIOS, and when it ends the desktop comes back.

## What the user sees

An exclusive app is a folder like any other:

```
mygame/
    main.py        two lines
    mygame.tx      the program
    icon.png
```

```python
import tulip
tulip.exec("mygame.tx")
```

So the launcher lists it, TULIP WORLD carries it, and `run("mygame")`
starts it. While it runs there is no task bar and no other app. It ends
by returning from its `main`, by calling the BIOS's exit, or by the
panic chord (below).

## How it takes over

Tulip's multitasking is cooperative. The Python host loop calls
`surfer.tick()` and then the current app's `frame()`; an app that is
not being called is suspended. So exclusivity needs no scheduler work:
`tulip.exec()` is one call from the host loop that does not return
until the program ends.

On the way in, `tulip.exec()`:

1. deactivates the app on screen and mutes every `synth.Group`;
2. stops the sequencer and resets AMY, so the program starts from a
   silent synth with every oscillator free;
3. loads the program and checks its API version;
4. starts it on a task of its own, and services its requests (files,
   network) from the MicroPython task while it runs.

On the way out it:

1. deletes the program's task and frees its memory;
2. resets AMY and calls `synth.resync()`, which already rebuilds every
   app's instruments and patterns after AMY's overload reset;
3. damages the whole screen and presents the app that was up before.

Running the program on its own task, with the MicroPython task waiting
on it, is what makes two other things possible: the MicroPython task
can answer file and network requests, and a program that hangs can be
killed without taking the machine down.

## The BIOS

One versioned struct of function pointers, handed to the program's
`main`. A header (`tulip_bios.h`) ships with the repo. Additions go on
the end and raise the minor version; a program names the version it
was built for and is refused, with a sentence, if the firmware is
older.

| group | calls | backed by |
|---|---|---|
| video | framebuffer pointer, width, height, stride; `present()` | surfer's direct mode. The pointer changes at every `present()` and the buffer it names holds an older frame, so a program redraws everything |
| keys | next key event; held keys | surfer's key queue (`surf_key_*`) |
| pads | state of pads 0..3 | `surf_pad_*`, so a USB pad, a Qw/ST Pad and the keyboard map all arrive the same way |
| touch | contacts with ids | the hal's touch feed, mouse included |
| MIDI | take a message with its port; send to a port | `midi_q.h`, AMY's output hook |
| sound | send an AMY event or wire string; an optional per-block callback that writes samples | `amy_add_event`; `amy_external_render_hook` or the bus post-process hook |
| CV, gate | read and write the jacks | `drivers/amy_p4.c` |
| time | microseconds; AMY's clock | `esp_timer`, `amy_sysclock` |
| files | open, read, write, close, list | the MicroPython task, by request. The drawer is LittleFS mounted through MicroPython's VFS, which C cannot reach on its own |
| network | fetch a URL; TULIP WORLD's key-value store | the MicroPython task, by request, through `net.py` and `worldnet.py` |
| exit | return to Tulip | |

The compositor is not in the table on purpose. A program that wants
widgets and labels is a tier 1 app. A later version could expose
surfer's drawing calls into the framebuffer (text, shapes, blits) so a
program does not have to bring a font.

## Loading

The program is position-independent RV32 code built with the toolchain
ESP-IDF installs. Two candidates for the loader:

- **Espressif's `elf_loader` component.** Loads a relocatable ELF
  against a table of exported symbols. Least code of ours. It was
  considered for the on-device compiler and dropped there because that
  compiler's output needs no linking; here the output is gcc's and does.
- **A loader of our own**, for a converted image (code, read-only data,
  data, zeroed data, a relocation list), in the manner of `rcc_link` in
  `drivers/cc.c`. More work, no dependency, and the conversion tool can
  refuse what we do not support.

Either way the program calls nothing by name except through the BIOS
table, so there is one pointer to hand over and no symbol table to keep
stable. It brings its own libc pieces (the toolchain's picolibc or
newlib, linked statically), compiled with the P4's hardware float.

## Where the code lives

Executable internal RAM is small. The on-device compiler takes its
memory with `MALLOC_CAP_EXEC`, and by our earlier measurements about
100 KB of that is free once the machine is up. That fits a small game.
It does not fit an emulator or anything with a large library.

**PSRAM looks usable for code, and this is the first thing to test.**
What the ESP-IDF 5.5.3 source says for the P4:

- PSRAM is mapped at `0x48000000..0x4c000000`, in the same cached
  address space as flash, which is where the firmware already executes
  from.
- The memory protection setup (`cpu_region_protect.c`) gives that
  whole range read, write and execute in its PMA entry, and its own
  comment lists external RAM among the regions left at "default all
  permissions" in PMP. Our builds do not enable the stricter split
  (`CONFIG_ESP_SYSTEM_PMP_IDRAM_SPLIT` is off).
- The P4's MMU entries carry no execute bit to withhold.
- IDF has a supported option, `CONFIG_SPIRAM_XIP_FROM_PSRAM`, that
  copies the whole firmware into PSRAM and runs it there. So the
  hardware executes from PSRAM by design. We do not need that option;
  it is the evidence.

So a block from the ordinary PSRAM heap should be executable as it
stands. Two things are not known until it is run:

- **Cache.** Code written through the data cache has to reach memory,
  and the instruction cache must not hold stale bytes for that range,
  before the jump. `esp_cache_msync()` is the call; which flags are
  enough on the P4 is the experiment.
- **Speed.** PSRAM is slower than internal RAM and is shared with the
  framebuffer and AMY's oscillators. A tight loop in PSRAM will run
  behind the same loop in internal RAM, by an amount nobody has
  measured. A program could mark its hot functions for the internal
  block and leave the rest in PSRAM.

The test is small: write a two-byte `ret` into a PSRAM block, sync,
call it; then a loop, timed against the same loop in internal RAM.

## Leaving when the program will not

^C cannot stop a C loop. The USB keyboard driver runs on its own task
and already recognises chords, so it gets one more: a panic chord
(ctrl+alt+Q, say) that sets a flag the waiting MicroPython task sees.
That task then deletes the program's task and runs the normal way out.
Memory the program took through the BIOS is tracked and freed; anything
else it held is lost, which is why the BIOS is the only allocator it is
given.

A program that faults reboots the board. That is the bargain of this
tier and the docs should say so in the first paragraph. The boot after
such a fault could note which app was running, the way `ui.last_crash()`
does for Python apps.

## Desktop and web: an interpreter

Not built, and no speed here is measured.

The Mac, Windows, Linux and web builds run the same `.tx` file the
board runs, through a RISC-V interpreter compiled into them. One file
for every Tulip, built once with the ESP toolchain.

- **The CPU.** An interpreter in C for what the program is compiled to:
  RV32 with multiply, atomics, single float and compressed
  instructions. `drivers/cc.c` already carries a small one for the
  on-device compiler, covering only what that compiler emits; this is
  the same idea at the full instruction set, perhaps 1,500 lines.
  Single-file RV32 emulators under MIT exist to start from. Float uses
  the host's.
- **Memory.** The program gets one flat block of guest memory for its
  code, data, stack and heap. Its pointers are offsets into that block,
  and the framebuffer is inside it (or mapped into it), so the program
  writes pixels the same way everywhere.
- **The BIOS.** Each call traps out of the interpreter into native
  code. `present()`, AMY, input, files and network run at native speed;
  only the program's own logic is interpreted. Pointers passed to a
  call are checked and translated at the boundary.

What this buys beyond running at all:

- **A sandbox.** Every load and store is bounds-checked and a run can
  carry an instruction budget, so a wild pointer or an endless loop is
  an error with a program counter and not a reboot. The desktop is
  where an exclusive app gets debugged.
- **The browser's loop.** A tab cannot block; it must return to the
  browser every frame. The interpreter stops at `wait_vsync()` and
  resumes on the next frame, which compiled code could not do without
  being rewritten. So the same program that loops forever on the board
  runs in a tab unchanged.

What it costs:

- **Speed.** A guess: near board speed on a current laptop, about half
  that in a browser. A program that fills the screen from its own loop
  every frame will feel it; one that leans on BIOS calls will not. This
  wants a benchmark before anything is promised.
- **The audio callback.** A per-block sample callback runs while the
  main program is in the middle of an instruction, so it needs a second
  interpreter context (its own registers and stack) over the same
  memory. On web, where audio renders on the main thread, its time
  comes out of the frame.
- **Timing.** The program runs at a different speed on each target, so
  it must pace from the BIOS clock and never from loop counts. The
  docs should say so, and the template should do it.
- **The panic chord and faults** are easier here than on the board: the
  host stops stepping.

The alternative was a second build per platform, a WebAssembly slice
beside the RISC-V one. A browser would run that near native speed. But
the author needs a second toolchain, the desktop still needs a
WebAssembly runtime, the two builds can drift apart, and on macOS
loading unsigned native code runs into the app's signing. One file and
one interpreter is the simpler promise.

## What still needs a new firmware

A different USB device class, a different sample rate or block size,
direct use of the radio, or replacing AMY outright. If one of those
comes up often, the answer is a BIOS addition.

## Sharing binaries

TULIP WORLD would be carrying native code nobody can read, which is new.
At the least an exclusive app should be marked as one on the board and
in the detail panel, and the first run of a downloaded one should ask.
Whether to require source alongside is a policy question, not a
technical one.

## Order of work

1. **PSRAM execution test** on the P4X. An afternoon; decides the size
   limit for everything after.
2. **Takeover and return with no loader.** A C program compiled into
   the firmware, started by `tulip.exec`, drawing to the framebuffer
   and playing AMY, then exiting. Proves the contract: every other
   app's sound and screen come back exactly.
3. **The BIOS header and version check**, with that same program moved
   behind the table.
4. **The loader**, and a `make` template so a program builds with one
   command against the ESP toolchain.
5. **The panic chord, and file and network requests.**
6. **The interpreter** for desktop and web, with a benchmark against
   the board.
7. **TULIP WORLD's marking, and the docs.**

## Open questions

- The file extension and the image format, which follow from the loader
  choice.
- Whether the BIOS exposes surfer's drawing calls in its first version.
- Whether a program may ask to keep the sequencer and other apps' sound
  running under it, for a visualiser. The default here is silence.
- How much of the BIOS should also be reachable from tier 2, so code
  can move up a tier without being rewritten.
