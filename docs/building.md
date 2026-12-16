# Building Tulip 2 from source

If you only want to run Tulip 2, [download it](../README.md#get-it) instead.

## Get the code

```
git clone https://github.com/shorepine/tulip2
cd tulip2
make submodules
```

**Don't clone with `--recursive`.** It pulls in 767 MB of MicroPython's
submodules for boards this repo doesn't build. `make submodules`
(`tools/bootstrap.sh`) checks out only what a build here reads.

## Mac

```
brew install sdl2
make run          # build "build/Tulip 2.app" and start it
```

`make app` builds it without starting it. `make run-src` starts Tulip
straight off the source tree, with no app bundle.

## Linux

```
sudo apt install build-essential pkg-config python3 git \
    libsdl2-dev libasound2-dev libffi-dev libfreetype-dev
make run
```

`make appimage` packages the same build as one file,
`build/appimage/Tulip_2-<arch>.AppImage`. An AppImage needs a glibc at least
as new as the machine it was built on, so the released ones are built in
Docker on Ubuntu 22.04: `make linux-appimage LINUX_ARCH=amd64` (or `arm64`).

## Windows

Cross-compiled with MinGW-w64 in Docker, from a Mac or a Linux machine:

```
make windows-zip  # build/windows/Tulip-2-windows.zip
```

The zip holds a `Tulip 2` folder with `tulip2.exe` and `SDL2.dll`. Files
live in `Documents\tulipcc2`. MIDI and the `ssh` app don't work on Windows
yet.

## Web

```
make web          # needs emscripten
make web-run      # ...and serve it on http://localhost:8000
```

## The boards

| | board | ESP-IDF |
|---|---|---|
| `make esp32-p4x` | ESP32-P4X Function EV Board, chip revision v3.x | v5.5.3 |
| `make esp32-p4` | the older EV board, chip revision v1.x | v5.5.1 |
| `make elecrow-v1` | Elecrow's first Tulip 2 prototype | v5.5.3 |

**The images are not interchangeable**: one built for v3.x silicon will not
boot on v1.x, or the other way round. Add `-flash PORT=/dev/...` to build
and flash (`make esp32-p4x-flash PORT=/dev/cu.usbmodem1234`).
[Building a Tulip 2](bench_wiring.md) covers the wiring, the toolchain and
flashing a prebuilt image without any of this.

## Working on it

```
make test         # boots, runs an app, takes a screenshot: the acceptance test
make lint         # checks every call against its definition; no build, no run
make shots        # every app's screenshot, into docs/img/, and docs/gallery.md
```

There is a headless test per area (`grep '^test-' Makefile` lists them), and
`make test-web` boots the web build in a headless Chrome.

| | |
|---|---|
| `python/` | the system: the prompt, the app model, sound, files, the editor |
| `apps/` | the apps that ship |
| `worldapps/` | apps published to TULIP WORLD instead |
| `drivers/` | the C hardware layer |
| `boards/`, `bindings/` | board definitions and the MicroPython builds |
| `server/` | [Tulip Friend, the art search and TULIP WORLD](../server/README.md) |
| `surfer/`, `amy/`, `micropython/` | submodules |

surfer stays a UI library: anything about how Tulip itself behaves belongs
in this repo. `CLAUDE.md` is the long version, with the reasons behind most
decisions.
