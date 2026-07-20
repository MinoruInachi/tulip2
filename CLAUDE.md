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
make esp32-p4     # SURFER_P4 board; needs IDF v5.5.1 (IDF_EXPORT=...)
make web          # tulip mode in a canvas (needs emscripten);
                  # make web-run serves surfer/build/web on :8000
```

`make test` must stay green. Device-only work uses `make esp32-p4-flash
PORT=/dev/...`.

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
port drives those). AMY is vendored but not yet wired into any build.
