# tulip5

**The next Tulip: the "OS" and application layer.**

tulip5 is where the [Tulip](https://tulip.computer)-like experience gets put
together — boot, the on-screen REPL, the app model, the filesystem, settings,
and the apps themselves. The layers underneath live in submodules:

- **[surfer](https://github.com/shorepine/surfer)** — widgets, drawing, and
  the MicroPython UI API. High-performance retained-mode compositor for the
  ESP32-P4, SDL2 desktop, and the browser.
- **[amy](https://github.com/shorepine/amy)** — the music synthesizer.
- **[micropython](https://github.com/micropython/micropython)** — pinned at
  v1.28.0 (first release with ESP32-P4 support).

The boundary: surfer stays a UI library; anything "Tulip the computer" —
how apps are launched and switched, what boots, what the user sees —
belongs here.

**[Your first Tulip 2 app](docs/first_app.md)** — a button, a sound
and a sprite, explained line by line.

**[The Tulip 2 API](docs/tulip5_api.md)** — everything you get from
Python: drawing, widgets, the app model, sound, MIDI, saved data, and a
walkthrough of [a first app](docs/hello.py). Every call in it is executed
by `make test-api`, so the examples cannot rot.

**[Tulip Friend](server/README.md)** — the API that writes Tulip apps
([live](https://tulip-friend-production.up.railway.app/health)).
Say "make me an app that bounces a ball" on the machine and get a folder
you can run. It reads this repo's own apps and docs with tools rather
than being told about the API, and it can only use art that really
exists in Kenney's library.

**[Building the bench](docs/bench_wiring.md)** — wiring a P4X EV kit into
the machine this repo is developed against: the one jumper modification
that USB host forces, the I2S DAC and ADC, MIDI, the shared I2C bus, and
the AMYboard for CV. Pins are quoted from the drivers that use them.

## Targets

| target | status |
|---|---|
| `make app` | `build/Tulip 2.app`, the desktop Tulip (`make run` builds and starts it) |
| `make mac` | just the MicroPython binary under it |
| `make esp32-p4x` | esp32 port, `TULIP_P4X` board — chip rev v3.x, IDF v5.5.3 |
| `make esp32-p4` | ...and rev v1.x, IDF v5.5.1. **Images are not interchangeable** |
| `make web` | webassembly port + surfer in a canvas (needs emscripten); `make web-run` serves it. AMY on Web Audio, Web MIDI in and out, and the whole app list bar parallax; `make test-web` boots it in a headless Chrome and fails on a traceback |
| `make shots` | every app's screenshot, into `docs/img/` |

## Get it

- **Mac**: [download Tulip 2 for macOS](https://tulip5-firmware.vercel.app/tulip5-macos.zip), unzip it and open
  `Tulip 2.app` (Apple silicon; signed and notarized). It updates itself
  from settings' Update tab.
- **Browser**: [tulip.computer/2](https://tulip.computer/2).
- **Windows** (10 and 11, x64; runs on ARM under Windows' own emulation):
  [download the zip](https://tulip5-firmware.vercel.app/tulip5-windows.zip),
  unzip it anywhere and run `Tulip 2\tulip2.exe`.
- **Linux** (glibc 2.35 and later: Ubuntu 22.04, Debian 12, Fedora 36 and
  newer): an AppImage for
  [x86_64](https://tulip5-firmware.vercel.app/tulip5-linux-x86_64.AppImage)
  or [arm64](https://tulip5-firmware.vercel.app/tulip5-linux-aarch64.AppImage).
  `chmod +x` it and run it.

## Quickstart (mac, from source)

```
brew install sdl2
git clone https://github.com/shorepine/tulip5
cd tulip5
make submodules   # one-time. NOT `clone --recursive` — see below
make run          # build Tulip 2.app and start it
```

You land in an on-screen MicroPython REPL. Try:

```python
>>> run("gamma9001")     # or any app below — see the gallery
>>> run("amyboard")      # they run side by side; ^Tab switches
>>> edit("mine.py")      # write your own, then run("mine")
```

`run(name)` starts an app, or brings it forward if it is already open; to
pick up an edit, quit it (`^Q`) and `run` it again. `make run-src` starts
Tulip straight off the source tree without building the app.

`make test` does exactly that headlessly (scripted REPL input + framebuffer
screenshot) — it's the acceptance test for the whole stack.

### Don't clone recursively

`make submodules` (which is `tools/bootstrap.sh`) checks out the three
submodules plus the **three** of micropython's twenty-six that a build here
actually reads — `lib/micropython-lib`, which the frozen manifests resolve
`require()` out of; `lib/berkeley-db-1.xx`, which the unix port names
unconditionally; and `lib/mbedtls`, which the unix port's SSL support
compiles. It clones bloblessly, so you pay for the revision you check out
rather than every revision there has ever been.

`--recursive` instead drags in **767 MB** of submodules for boards this repo
does not build — renesas/fsp is 218 MB of it, btstack 107, tinyusb 52 — and
nothing anywhere will ever compile a line of them.


## Linux, from source

```
sudo apt install build-essential pkg-config python3 git \
    libsdl2-dev libasound2-dev libffi-dev libfreetype-dev
git clone https://github.com/shorepine/tulip5
cd tulip5
make submodules
make run          # builds and starts it from the checkout
```

`make appimage` packages the same build as one file,
`build/appimage/Tulip_2-<arch>.AppImage`. `make linux-appimage LINUX_ARCH=amd64`
(or `arm64`) builds it in Docker on Ubuntu 22.04 instead, which is what
makes it run on older distributions — an AppImage runs anywhere whose
glibc is at least as new as the one it was built against.

## Windows, from source

The Windows build is cross-compiled with MinGW-w64, in Docker, from a Mac
or a Linux machine:

```
make submodules
make windows-zip  # build/windows/Tulip-2-windows.zip
```

The zip holds a `Tulip 2` folder with `tulip2.exe` and `SDL2.dll`; unzip
it anywhere and double-click the exe. Your files live in
`Documents\tulipcc2`. Networking (World, friend, atlas, updates) goes
through Windows' own WinHTTP. `ssh` is not available on Windows, and MIDI
is not wired up there yet.
## Current state

The application layer lives here now: boot, the on-screen REPL, the app model
and task bar, the filesystem, settings, the editor, AMY wiring, MIDI in and
out, and per-app saved data.
Several apps run at once and one is on screen; `^Q` quits the one you are
looking at and `^Tab` moves to the next. `make esp32-p4x` is the current
board (chip rev v3.x); `make esp32-p4` still builds for the older v1.x
silicon, and the two images are not interchangeable.

## The apps

Every one of these is in the launcher, and every picture below is a real
framebuffer dump from `make shots` — the same headless path `make test`
uses, so they cannot drift from what the machine actually draws.

### friend

A code-writing helper, as if it had shipped in 1990 — `friend` at the prompt,
the way you would type `claude` in a terminal. Today it echoes you back:
nothing is wired to a model yet.

![friend](docs/img/friend.png)

### tracker

A Soundtracker on one textgrid: four channels, eight patterns

![tracker](docs/img/world/tracker.png)

### amyboard

The AMYboard synth panel — every knob, per-channel, with MIDI-CC learn

![amyboard](docs/img/amyboard.png)

### tb303

A Roland TB-303: the real panel over one AMY oscillator

![tb303](docs/img/tb303.png)

### gamma9001

Gamma 9001, the drum machine

![gamma9001](docs/img/gamma9001.png)

### voices

The Juno-6 and DX7 banks, and a multitouch keyboard

![voices](docs/img/voices.png)

### midimon

Incoming MIDI as raw hex beside plain English

![midimon](docs/img/midimon.png)

### audioview

What AMY is putting out: scope, waveform, spectrum and spectrogram, L
and R, drawn from the render tap in `drivers/audio_tap.h`

![audioview](docs/img/audioview.png)

### midicontrol

Ten faders and ten knobs, each one assignable to its own CC and namable

![midicontrol](docs/img/midicontrol.png)

### editor

tulip-pye — the editor, with syntax colour and a file dialog

![editor](docs/img/editor.png)

### parallax

A three-layer parallax shooter, frame-rate locked

![parallax](docs/img/parallax.png)

### rally

Rally 1000 — Mille Bornes, cards drawn rather than baked

![rally](docs/img/world/rally.png)

### solitaire

Klondike and Golf, from one Kenney atlas

![solitaire](docs/img/solitaire.png)

### forest

A sprite camera over a baked world

![forest](docs/img/forest.png)

### space

Sprites, transformed

![space](docs/img/world/space.png)

### pulse

Shapes, baked at load time

![pulse](docs/img/pulse.png)

### paint

Draw with a finger

![paint](docs/img/world/paint.png)

### widgets

Every widget surfer exposes, each under a live readout

![widgets](docs/img/widgets.png)

### fontshow

All 45 baked faces, with their measured metrics

![fontshow](docs/img/fontshow.png)

### padtest

Gamepads: USB XInput and the i2c Qw/ST Pad

![padtest](docs/img/padtest.png)

### settings

Fonts, colour and volume — a plain-Python prefs file behind it

![settings](docs/img/settings.png)

