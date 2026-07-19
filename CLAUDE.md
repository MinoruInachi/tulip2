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

Day one: repo scaffold + the three submodules + build glue delegating to
surfer's `mpy` / `mpy-p4` targets with `MPY_DIR` pointed at our vendored
micropython. Tulip mode itself still lives in surfer
(`bindings/surfer/tulip.py`, examples in `bindings/surfer/examples/`); the
application layer will migrate here and grow. AMY is vendored but not yet
wired into any build.
