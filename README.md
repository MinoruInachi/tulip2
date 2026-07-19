# tulip5

**The next Tulip: the "OS" and application layer.**

tulip5 is where the [Tulip](https://tulip.computer)-like experience gets put
together — boot, the on-screen REPL, the app model, the filesystem, settings,
and the apps themselves. The layers underneath live in submodules:

- **[surfer](https://github.com/shorepine/surfer)** — widgets, drawing, and
  the MicroPython UI API. High-performance retained-mode compositor for the
  ESP32-P4, SDL2 desktop, and (later) web.
- **[amy](https://github.com/shorepine/amy)** — the music synthesizer.
- **[micropython](https://github.com/micropython/micropython)** — pinned at
  v1.28.0 (first release with ESP32-P4 support).

The boundary: surfer stays a UI library; anything "Tulip the computer" —
how apps are launched and switched, what boots, what the user sees —
belongs here.

## Targets

| target | status |
|---|---|
| `make mac` | MicroPython unix port + surfer in an SDL2 window |
| `make esp32-p4` | MicroPython esp32 port, `SURFER_P4` board (needs IDF v5.5.1) |
| `make web` | MicroPython webassembly port + surfer in a canvas (needs emscripten); `make web-run` serves it |

## Quickstart (mac)

```
brew install sdl2
git clone --recursive https://github.com/shorepine/tulip5
cd tulip5
make submodules   # one-time: micropython's unix-port sub-submodules
make run          # build, then boot tulip mode
```

You land in an on-screen MicroPython REPL. Try:

```python
>>> s = surfer.slider(700, 120)
>>> screen.add(s)
>>> import gamma9001     # the Gamma 9001 drum machine UI
```

`make test` does exactly that headlessly (scripted REPL input + framebuffer
screenshot) — it's the acceptance test for the whole stack.

## Current state

Day one. The running "tulip mode" (REPL-on-glass + `import gamma9001`) is
surfer's `bindings/surfer/tulip.py`, built against the vendored micropython.
The plan is to grow the real application layer here — boot/app model,
filesystem, AMY audio wiring — and slim surfer's copy back down to a demo.
