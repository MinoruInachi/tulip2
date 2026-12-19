# Tulip 2

**A small computer for making music, games and art in Python.** It starts
at a Python prompt with a synthesizer, a fast graphics engine, a code
editor, a pixel editor and a drum machine already on it. Write an app, run
it beside the others, and share it from the same machine.

**[Try it in your browser](https://tulip.computer/2)** · **[FAQ: when can I buy one?](https://tulip.computer/2/faq.html)** · [Download](#get-it) · [Write your first app](docs/first_app.md) · [API](docs/tulip2_api.md) · [Build the hardware](#build-the-hardware) · [Discord](https://discord.gg/TzBFkUb8pG)

[![Watch the Tulip 2 video on YouTube](https://i.ytimg.com/vi/pO4N9P365-Q/maxresdefault.jpg)](https://www.youtube.com/watch?v=pO4N9P365-Q)

**[▶ Watch the video](https://www.youtube.com/watch?v=pO4N9P365-Q)**

| | |
|---|---|
| ![The Python prompt](docs/img/repl.png) | ![The gamma9001 drum machine](docs/img/gamma9001.png) |
| ![An isometric 3D scene](docs/img/isostage.png) | ![The pixel editor](docs/img/pixie.png) |

Tulip 2 runs on its own touchscreen hardware, as an app on Mac, Windows and
Linux, and in a web browser. The same Python runs on all of them. It is open
source, and the successor to the
[Tulip Creative Computer](https://github.com/shorepine/tulipcc).

## Get it

| | |
|---|---|
| **Browser** | [tulip.computer/2](https://tulip.computer/2), nothing to install. Your files stay in the browser |
| **Mac** | [tulip2-macos.zip](https://tulip2-firmware.vercel.app/tulip2-macos.zip): Apple silicon, macOS 15 or later. Unzip and open `Tulip 2.app` |
| **Windows** | [tulip2-windows.zip](https://tulip2-firmware.vercel.app/tulip2-windows.zip): Windows 10 or 11, x64. Unzip and run `tulip2.exe` |
| **Linux** | AppImage for [x86_64](https://tulip2-firmware.vercel.app/tulip2-linux-x86_64.AppImage) or [arm64](https://tulip2-firmware.vercel.app/tulip2-linux-aarch64.AppImage): Ubuntu 22.04, Debian 12, Fedora 36 or later. `chmod +x` it and run it |

These are always the latest build. On Windows, MIDI and the `ssh` app don't
work yet.

Then, at the prompt:

```python
run("gamma9001")     # a drum machine
run("tb303")         # ...and a bass line: start both and they stay in time
edit("mine.py")      # write your own; run("mine") starts it
```

ctrl+Tab switches between running apps and ctrl+Q quits the one on screen. The
tulip button at the bottom left lists everything.

## What's new since the first Tulip

| | Tulip CC | Tulip 2 |
|---|---|---|
| **Processor** | ESP32-S3 | ESP32-P4X, two cores at 400 MHz |
| **Memory** | 8.5 MB | 32 MB |
| **Screen** | 7", 1024x600, 256 colours, 30 fps by default | 9", 1024x600, 65,536 colours, up to 60 fps |
| **Graphics** | up to 32 sprites and a background | sprites that scale, turn and fade, vector shapes, smooth type, emoji, 3D models |
| **Sound** | [AMY](https://github.com/shorepine/amy) | AMY, with a mixer channel and effects for every app |
| **Audio latency** | 256-sample blocks at 44.1 kHz (5.8 ms) | 64-sample blocks at 48 kHz (1.3 ms) |
| **Speed when you need it** | Python | Python, plus a C compiler on the machine |
| **Ports** | USB serial, USB host, I2C, audio out, MIDI in and out | USB serial, USB gadget, two USB host, I2C, microSD, audio in and out, MIDI in and out, CV in and out, gate in and out. On internal headers: S/PDIF, a second CV in and out, USB host 3 and 4 |
| **What USB does** | keyboard, mouse and MIDI | those, and it plugs into a computer as a serial port, MIDI interface, sound card, SD card reader and camera |
| **Bluetooth** | no | Bluetooth LE keyboards and mice, and Bluetooth MIDI to a Mac, iPhone or iPad |
| **Off the hardware** | web, Mac, Linux, WSL | web, Mac, Windows, Linux |

What that means when you use it:

- **Apps run side by side.** Up to twelve at once, on a task bar. A drum
  machine and a bass line in two windows share one clock, and both keep
  playing while you write code in a third.
- **An app that crashes only takes itself down.** You get the error at the
  prompt and everything else keeps running.
- **You can ask for an app.** `friend` writes Tulip apps from a
  description, tries them, and fixes them when they break.
- **The tools are on the machine.** Draw a sprite, search 48,000 free
  ones, edit the code and hear the result without leaving
  it.
- **C when Python is too slow.** Write a shader, an audio effect or an
  oscillator in the editor; the machine compiles it in milliseconds and
  runs it. See [C on the machine](docs/c_cc.md).
- **Sharing is built in.** TULIP WORLD has apps to download, a chat room
  and high scores for every game.

## Some of what's on it

Every picture here is what the machine draws, saved straight from its
screen. [See all of them](docs/gallery.md).

### Make music

| | |
|---|---|
| ![tb303](docs/img/tb303.png)<br>**tb303**: a Roland TB-303 bass line, panel and all | ![voices](docs/img/voices.png)<br>**voices**: Juno-6 and DX7 sounds on a multitouch keyboard |
| ![amyboard](docs/img/amyboard.png)<br>**amyboard**: every knob of the synth | ![midicontrol](docs/img/midicontrol.png)<br>**midicontrol**: ten faders and ten knobs that send MIDI |

### Make apps

| | |
|---|---|
| ![friend](docs/img/friend.png)<br>**friend**: describe an app and it writes it (needs a free TULIP WORLD account) | ![editor](docs/img/editor.png)<br>**editor**: Python and C, with colour |
| ![atlas](docs/img/atlas.png)<br>**atlas**: search Kenney's free art library and save into your app | ![shaders](docs/img/shaders.png)<br>**shaders**: procedural drawing, including one you write in C |

### Play

| | |
|---|---|
| ![parallax](docs/img/parallax.png)<br>**parallax**: a scrolling shooter with music | ![track](docs/img/world/track.png)<br>**track**: a race in a 3D diorama, from TULIP WORLD |
| ![solitaire](docs/img/solitaire.png)<br>**solitaire**: Klondike and Golf | ![leaderboard](docs/img/world_games.png)<br>**world**: shared apps, chat and high scores |

## Write an app

An app is a Python file, or a folder with a `main.py` in it. This is a
whole one:

```python
import surfer
import ui


class Bounce(ui.App):
    def build(self):                    # once, as the app starts
        self.x, self.vx = 40.0, 3.0
        self.dot = surfer.rect(40, 60, 20, 20, surfer.rgb(255, 80, 80))
        self.ui.add(self.dot)

    def frame(self):                    # every frame, while it's on screen
        self.x += self.vx
        if not 0 < self.x < ui.W - 20:
            self.vx = -self.vx
        self.dot.x_pos = int(self.x)
        return True


Bounce().present()
```

- **[Your first Tulip 2 app](docs/first_app.md)**: a button, a sound and a
  sprite, explained line by line
- **[The Tulip 2 API](docs/tulip2_api.md)**: drawing, widgets, sound, MIDI,
  saved data and everything else
- **[Sound in depth](docs/synth.md)** and **[C on the machine](docs/c_cc.md)**

## Build the hardware

Tulip 2 hardware isn't for sale yet. We're hoping to have it available by
the middle of 2027; [register your interest](https://tulip.computer/2/faq.html#buy)
to hear more. You can build a prototype now from
Espressif's ESP32-P4X Function EV Board, which comes with the touchscreen,
plus a small audio board. [Building a Tulip 2](docs/bench_wiring.md) has the
parts, the wiring and the firmware to flash; MIDI, CV and gate jacks are
optional.

If you want a Tulip you can buy today, that's the
[Tulip CC](https://tulip.computer).

## Build the software

```
brew install sdl2
git clone https://github.com/shorepine/tulip2
cd tulip2
make submodules      # not `git clone --recursive`
make run
```

That is a Mac; [Building from source](docs/building.md) covers Linux,
Windows, the web, the boards and the tests.

Tulip 2 is three projects and this one:
[surfer](https://github.com/shorepine/surfer) draws the screen,
[AMY](https://github.com/shorepine/amy) makes the sound, and
[MicroPython](https://micropython.org) runs the code. This repository is the
computer they add up to: the prompt, the apps, the files, the settings and
the hardware drivers.

Questions and bug reports are welcome on
[Discord](https://discord.gg/TzBFkUb8pG) or in
[the issues](https://github.com/shorepine/tulip2/issues).

Tulip 2 is MIT licensed. Some bundled parts have their own licences; they
are listed in [LICENSE](LICENSE).
