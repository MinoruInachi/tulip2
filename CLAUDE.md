# CLAUDE.md — tulip5

tulip5 is the Tulip "OS" and application layer: boot, the on-screen REPL,
the app model, filesystem, settings, apps. It composes three submodules:

- `surfer/` — widgets, drawing, MicroPython UI API. Has its own CLAUDE.md
  and DESIGN.md; those rules govern any change made there.
- `amy/` — the synth.
- `micropython/` — pinned v1.28.0. Never commit changes inside it.

## The boundary (the reason this repo exists)

Application-layer code goes HERE, not in surfer. surfer is a UI library:
node types, widgets, text, hal backends, the `surfer` Python module. If a
change is about how Tulip-the-computer behaves — app launching/switching,
boot, storage, audio wiring, the REPL experience — it belongs in tulip5.
When a task seems to need surfer changes, the test is: "would a non-Tulip
user of surfer want this?" If no, find a way to do it on top of surfer's
Python API instead. Submodule bumps are fine; drive-by feature additions to
surfer from a tulip5 task are not — ask first.

## Build & test

```
make submodules   # one-time after clone
make mac          # mpy-cross + unix port + surfer (SDL2)
make run          # boot tulip mode (on-screen REPL)
make test         # headless: feeds `import gamma9001` to the REPL,
                  # screenshots to build/tulip5_smoke.ppm — the
                  # acceptance test for any change
make esp32-p4     # TULIP_P4  board: chip rev v1.x, IDF v5.5.1, 360 MHz
make esp32-p4x    # TULIP_P4X board: chip rev v3.1, IDF v5.5.3, 400 MHz
make web          # tulip mode in a canvas (needs emscripten);
                  # make web-run serves surfer/build/web on :8000
```

`make test` must stay green. Device-only work uses `make esp32-p4-flash
PORT=/dev/...` (or `esp32-p4x-flash`).

## Two P4 boards, two toolchains — images are NOT interchangeable

Espressif split the P4 at chip revision v3.x (marketed "P4X"): v1.x and
v3.x silicon **cannot share a firmware image**, and IDF < 5.5.3 cannot
build for v3.x at all. So each board gets its own IDF and its own board
def, selected by target:

| target | board | silicon | IDF | CPU |
|---|---|---|---|---|
| `esp32-p4`  | `boards/TULIP_P4/`  | rev v1.x (EV-Board v1.4) | v5.5.1 | 360 MHz |
| `esp32-p4x` | `boards/TULIP_P4X/` | rev v3.1 (P4X EV-Board)  | v5.5.3 | 400 MHz |

Everything except the revision is shared: `TULIP_P4X` references
`TULIP_P4/sdkconfig.surfer` and includes its manifest, so PSRAM/flash/
partitions/USB-hub config and the frozen payload have one source of
truth. Only `sdkconfig.rev1` / `sdkconfig.rev3` differ. **Do not put a
CPU-frequency or revision knob in the shared file** — on IDF ≥ 5.5.3 the
360 MHz option is gated behind `ESP32P4_SELECTS_REV_LESS_V3`, so it would
be silently dropped from the P4X build.

`make esp32-p4-idf` installs the v5.5.3 toolchain (one-time; expects the
repo cloned at `~/esp/esp-idf-v5.5.3`). Override either with
`IDF_V1X=` / `IDF_V3X=`.

**Measured** (BENCH.md; our P4X board reports rev **v3.2**): parallax
mean 51.5 → 60.3 fps (+17%), and compose cost at large damaged areas
fell 42–51% — far more than the 11% clock bump, so the wider PPA SRM
block / 2D-DMA (8×8 → 32×32) is doing real work. The ~85 µs per-op
setup floor is unchanged, so "bake at final size, avoid many small ops"
still holds. **Minimum fps did not improve** (38.0 → 37.3): the worst
frames are bound by something other than compose bandwidth, and that is
the thing to chase next. IDF still has no USB Transaction Translator
even at 6.0 — the FS-OTG host path stays mandatory.

**DSI gotcha, cost a boot loop:** do not set
`.phy_clk_src = MIPI_DSI_PHY_CLK_SRC_DEFAULT` in the DSI bus config. On
IDF ≥ 5.5.3 that name is a compat #define for the *legacy* PLL_F20M
reference, which is illegal on v3.x silicon — it compiles and then
abort()s in the HAL with no message. Leave the field 0 and let
`esp_lcd_new_dsi_bus` choose per revision. Consequence: the PHY PLL
reference is XTAL on v3.x, not PLL_F20M, and the panel runs **60.4 Hz**
there vs 69.7 Hz on v1.x — so never hardcode the refresh, always use the
measured `surfer.frame_rate()` return.

## Current state

tulip5 owns the **ESP32-P4 device layer**. `make esp32-p4` builds it here
(not by delegating to surfer): `boards/TULIP_P4/` is the board def,
`micropython.cmake` pulls surfer's core/hal/widgets/`surfer` module as a
pure library plus tulip5's own hardware drivers in `drivers/`:

- `drivers/usb_input.c` — USB-host HID keyboard + XInput gamepad. Reads
  USB and PUSHES abstract input into surfer's feed API
  (`surf_key_event`/`surf_key_set_held`, `surf_pad_*`); surfer never sees
  USB. Runs on the P4's **Full-Speed OTG** (peripheral 1, GPIO 26/27) so a
  hub enumerates at FS with no Transaction Translator — keyboard + joystick
  through one hub (see [[p4-usb-host]]; needs the bench rewire: LCD
  backlight/reset moved to GPIO 4/5).
- `drivers/port_p4.c` — DSI panel + GT911 i2c touch + USB bringup;
  implements surfer's host/hal port interface.

**The boundary rule (now enforced):** surfer is a UI library with an
abstract input-feed API and holds NO usb/i2c/HID/board code; tulip5 owns
the hardware drivers and the board. Input flows driver → `surf_*` feed API
→ the `surfer` Python module. A game reads `surfer.pad(0)` / `surfer.keys()`
and never learns the source (keyboard vs gamepad merge on one pad).

Tulip mode + examples still live in surfer (`bindings/surfer/tulip.py`,
`bindings/surfer/examples/`); the TULIP_P4 manifest freezes them from the
submodule. That application layer is next to migrate here. `make mac` /
`make web` still build surfer's desktop/browser forms (surfer's own SDL
port drives those).

**AMY is live on device**: the pinned `amy/` submodule compiles
unmodified into both boards, driven by `drivers/amy_p4.c` — the
clean-room replacement for tulipcc's amy_connector. Two bench setups,
selected in `drivers/amy_hw.h` (pin maps in amy_p4.c's header; both use
shell I2C on controller 0 — **controller 1 belongs to touch** — and
MIDI on UART1 46/47):

- **AMY_PROTO (current)**: PCM5101 DAC + PCM1808 ADC + MIDI FeatherWing,
  P4 as I2S master (the amy/docs/arduino.md audio-in rig). CV via the
  AMYboard shell's I2C chips iff the GP8413 answers a probe at start.
  Ear-verified 2026-07-22: audio out + MIDI IN. Unverified: PCM1808
  audio-in, CV (calibration constants copied from S3, unchecked),
  MIDI OUT.
- **AMYBOARD_SHELL**: the full AMYboard with its S3 held in reset, P4 as
  I2S slave on the PCM9211's 512·fs clock. Ear-verified 2026-07-21.

tulip.py auto-starts AMY. Test: `import amy;
amy.send(synth=1, vel=1, note=60)`. `c_amy` is the C module (send_wire,
midi_in, cv_out/cv_in, set_cv_from_osc); the frozen `amy` package binds
it.

**FreeRTOS tick is 1 kHz (sdkconfig.surfer), and must stay 1 kHz**: amy
computes its MIDI uart timeout as `1/portTICK_PERIOD_MS`, which at MP's
default 100 Hz tick is integer-zero — the MIDI task then busy-spins
core 0 at 100% at priority MAX-2, starving esp_timer. Found as
"parallax cpu reads 100%/14%". Note sdkconfig defaults only apply to a
FRESH build dir: after changing them, delete build-*/sdkconfig or the
cached config silently wins.

Build landmines documented in micropython.cmake, learned the hard way:
MP compiles usermod sources into TWO cmake targets in different
directory scopes, so per-file `set_source_files_properties` silently
diverges the copies (use wrapper TUs like `drivers/amy_i2s.c` instead),
and the elf-side compile does not inherit IDF's `ESP_PLATFORM` define
(set via INTERFACE definitions or amy compiles hollow and the link
fails with multiple definitions).
