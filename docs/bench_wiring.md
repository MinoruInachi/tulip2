# Building a Tulip 2

Tulip 2 hardware isn't for sale yet, but you can build the machine it is
developed on. This is how to wire an ESP32-P4X Function EV Board into one: panel and touch, USB host for a keyboard and a
gamepad, audio out, audio in, MIDI in and out, and — optionally — the
AMYboard shell for CV.

Everything here is taken from the drivers that actually run it, and each
section says which file owns the numbers. If you change a pin, change it
there: the drivers are the only place pins are named, and nothing
discovers them at runtime.

> **The P4 is not 5 V tolerant.** Every board below is powered from
> **3V3**, including the MIDI FeatherWing, which will happily run at 5 V
> and then drive 5 V logic into a P4 pin. Check this before power-up,
> not after.

---

**The short version:** get the board and its screen (§1), move two wires
(§2), connect an audio DAC (§4), and flash the prebuilt firmware
([§7](#7-flash-it)). Everything else is optional.

---

## 1. What you need

| | | why |
|---|---|---|
| **ESP32-P4X-Function-EV-Board** | chip rev v3.x | `make esp32-p4x`. A rev v1.x board is also supported (`make esp32-p4`) but **the images are not interchangeable** and it needs a different IDF — see §7 |
| the kit's **1024x600 MIPI-DSI panel** | 7" | with the GT911 capacitive touch it ships with |
| **PCM5102A** I2S DAC breakout | | audio out. The driver header says PCM5101; they are the same family and the same wiring |
| **PCM1808** I2S ADC breakout | | audio in. Optional — nothing in tulip2 requires it, and audio-in is still unverified on this rig |
| **MIDI FeatherWing** (Adafruit) | 3V3 | MIDI in and out on DIN sockets |
| a **USB hub** | | so a keyboard and a gamepad can be plugged in at once |
| 2x dupont jumpers | | the one modification, §2 |
| *optional:* an **AMYboard** | | CV in and out, over I2C. §6 |
| *optional:* a **Pimoroni Qw/ST Pad** | | an I2C game controller. §5.5 |

---

## 2. The one modification: move backlight and panel reset

**Do this first.** It is two jumper wires, no soldering, and nothing
works properly without it.

The EV board wires the panel's backlight and reset to **GPIO 26 and 27**.
Those two pins are the **Full-Speed USB OTG PHY** (D− and D+), and the
FS port is the one tulip2 runs USB host on — because a hub enumerating
at Full Speed needs no Transaction Translator, and **IDF still has no TT
layer even at 6.0**, so a Full-Speed keyboard behind a High-Speed hub is
simply impossible.

So move them:

| signal | stock pin | move to |
|---|---|---|
| LCD backlight | GPIO 26 | **GPIO 4** |
| LCD reset | GPIO 27 | **GPIO 5** |

Owned by `drivers/port_p4.c` (`PIN_BACKLIGHT`, `PIN_LCD_RST`). Both EV
boards are wired the same way.

**Symptom if you skip it:** USB host and the panel fight over two pins.
You get some combination of a dark screen, a panel that never resets,
and a keyboard that never enumerates — and none of it looks like a
wiring problem, because the firmware boots fine.

---

## 3. The pin map

All on header **J1**. The physical positions in brackets are the ones
recorded in `drivers/amy_p4.c`; count them once and trust the GPIO
numbers after that.

| GPIO | J1 | direction | goes to |
|---|---|---|---|
| **20** | J1-13 | out | PCM1808 **SCKI** (256·fs master clock) |
| **21** | J1-11 *(bottom row, 6th from left)* | out | **BCK** on both the 5102 and the 1808 |
| **22** | J1-12 *(top row, 6th from left)* | out | **LRCK / LCK** on both |
| **23** | J1-7 *(bottom row, 4th from left)* | out | PCM5102 **DIN** |
| **6** | J1-15 *(bottom row, 8th from left)* | **in** | PCM1808 **OUT** |
| **46** | J1-36 *(top row, 3rd from right)* | **in** | MIDI FeatherWing **RX** |
| **47** | J1-37 *(bottom row, 2nd from right)* | out | MIDI FeatherWing **TX** |
| **32** | J1-26 | bidir | I2C **SDA** (shared bus) |
| **33** | J1-29 | bidir | I2C **SCL** (shared bus) |
| **4** | — | out | LCD backlight *(jumper, §2)* |
| **5** | — | out | LCD reset *(jumper, §2)* |
| 26 / 27 | — | — | **USB FS OTG D− / D+.** Do not use for anything else |
| 7 / 8 | — | — | GT911 touch I2C. **Not yours** — see §5.4 |

Sources: `drivers/amy_p4.c` (I2S + MIDI), `drivers/i2c_shell.h` (the
shared bus), `drivers/port_p4.c` (panel, touch, USB).

---

## 4. Audio

### 4.1 PCM5102A — audio out

| DAC pin | to |
|---|---|
| VIN / 3V3 | **3V3** |
| GND | GND |
| BCK | GPIO **21** |
| LCK (LRCK) | GPIO **22** |
| DIN | GPIO **23** |
| **SCK** | **GND** |

**SCK to ground is the one that catches people.** The PCM510x generates
its own clock from BCK when SCK is held low; leave it floating and the
part may lock, may not, and may sound fine until the room warms up. The
driver leaves that pin unused deliberately (`5101 SCK stays low`) — the
only 256·fs master clock in this rig goes to the *ADC*.

Most breakouts also carry FMT, XSMT, FLT and DEMP. The defaults on a
typical board (I2S format, un-muted) are what you want; if yours breaks
them out un-strapped, tie **FMT low** (I2S) and **XSMT high** (un-mute).
That last paragraph is the part's datasheet rather than this repo — the
firmware never touches those pins.

### 4.2 PCM1808 — audio in (optional)

| ADC pin | to |
|---|---|
| 3.3V | **3V3** |
| GND | GND |
| **SCKI** | GPIO **20** |
| BCK | GPIO **21** |
| LRC | GPIO **22** |
| OUT | GPIO **6** |
| **MD0, MD1, FMT** | **GND** |

MD0/MD1/FMT low straps the 1808 as an I2S **slave** — which is what it
must be, because in this setup the **P4 is the I2S master** and clocks
both parts. This is amy's own `docs/arduino.md` "Audio input DACs" rig,
on a P4.

> **Not verified.** Audio *out* and MIDI are ear- and loopback-verified
> on this bench; the PCM1808 input path has never been confirmed working.
> If you get it going, that is worth a note back.

### 4.3 What the firmware does with them

`drivers/amy_hw.h` picks the setup, and exactly one of the two flags is
1:

```c
#define TULIP_AMY_HW_PROTO 1     /* this document */
#define TULIP_AMY_HW_SHELL 0     /* the AMYboard shell — §6 */
```

`AMY_PROTO` needs no I2C and probes nothing, so AMY always starts. You
should hear a startup bleep the first time it boots.

---

## 5. Everything else on the board

### 5.1 MIDI

The FeatherWing's **RX → GPIO 46** and **TX → GPIO 47**, on UART1. Power
it from **3V3** (see the warning at the top).

Both directions are verified — see §8 for the loopback that proves it in
one run.

### 5.2 USB host: keyboard and gamepad

Use the **Full-Speed OTG port** (the one on GPIO 26/27 that §2 freed
up). Plug a hub into it and you can have a USB HID keyboard *and* an
XInput gamepad at once; `drivers/usb_input.c` handles up to four devices
and feeds surfer's abstract input API, so nothing above the driver
learns that USB exists.

**Why FS and not HS:** a Full-Speed device behind a High-Speed hub needs
a Transaction Translator, and IDF has no TT layer. Running the host at
FS means the hub enumerates at FS and the question never arises.

### 5.3 The shared I2C bus — SDA 32 / SCL 33

One bus, several owners, and **nobody creates it for themselves**:
everything asks `drivers/i2c_shell.h` and the first ask makes it.

That is not tidiness. `i2c_new_master_bus` claims the *controller*, so
the second caller gets nothing — and the order is not fixed, because the
Qw/ST Pad comes up inside `surfer.init()` while AMY starts later from
`tulip.py`. Whichever ran first would lock the other out.

Addresses currently on it:

| address | device |
|---|---|
| 0x21 / 0x23 / 0x25 / 0x27 | Qw/ST Pad (four, one per pad slot) |
| 0x40 | PCM9211 codec *(AMYboard; answers whenever its I2C is wired, used only by the full shell)* |
| 0x48 | ADS1015 CV ADC *(AMYboard)* |
| 0x58 | GP8413 CV DAC *(AMYboard)* |
| 0x5A | nulllab mini-joystick module (power it from **3V3**, not the 5 V its README names) |

`c_amy.i2c_scan()` at the prompt lists what answers; settings' Devices
tab labels the same list. Nothing on the list means nothing is wired
(a bus with no pull-ups reads high on its own and drops to 0 under the
P4's internal pull-down); every address answering means a floating
line, not a crowded bus.

### 5.4 The touch bus is NOT that bus

The GT911 touch panel is on **I2C controller 1, GPIO 7/8**, owned by
`drivers/port_p4.c`. Do not hang anything off it and do not try to
create controller 1 yourself — that collision fails
`i2c_new_master_bus`, and before `start()` learned to raise, it was a
silent bring-up failure.

### 5.5 Qw/ST Pad (optional)

A Pimoroni Qw/ST Pad is a TCA9555 expander behind a Qwiic/STEMMA-QT
plug: plug it into the shared bus (§5.3) and it works. Its four address
jumpers (0x21/0x23/0x25/0x27) map onto surfer's four pad slots, so four
pads and a splitter cable is local multiplayer.

It writes pad **source 0**, the same channel a USB gamepad writes, so a
pad left at the default 0x21 will fight a plugged-in XInput controller
over pad 0. That is the right default — both are "player 1's
controller". Move the pad to 0x23 to use both at once.

---

## 6. The AMYboard shell (optional, for CV)

Two ways to have an AMYboard in this bench, and they are different
setups, not different wiring of one:

**CV only, on top of §4.** Leave `TULIP_AMY_HW_PROTO` at 1 and connect
only the AMYboard's **I2C** to the shared bus. The driver probes for the
**GP8413 at 0x58** and the **ADS1015 at 0x48** during start; each half
of CV exists if its chip answers and is silently absent if it does not,
so the same firmware runs on a bench with no AMYboard at all. Audio
still comes from the PCM5102. This is the setup verified on the bench
on 2026-09-17 with an AMYboard **v1.5**, and it is four things:

1. **Power the AMYboard from its own USB-C.** Every I2C device on it
   and the ±12 V analog rails behind the CV jacks come from its own
   regulators. Nothing on the Tulip powers anything on the AMYboard,
   and nothing on the AMYboard powers the Tulip. The wires below give
   the two boards the one thing they must share, a ground.
2. **Three wires from the AMYboard's `I2C_HOST` Grove header to J1**,
   and nothing else between the boards:

   | I2C_HOST pin (Grove colour) | signal | P4X J1 |
   |---|---|---|
   | 1 (yellow) | SCL | J1-29, GPIO 33 — bottom row, 6th from the right |
   | 2 (white) | SDA | J1-26, GPIO 32 — top row, 8th from the right |
   | 3 (red) | 3V3 | **leave unconnected** — it is the AMYboard's own rail coming OUT |
   | 4 (black) | GND | any J1 GND |

3. **Hold the AMYboard's S3 in reset.** Its IO17/IO18 sit on the same
   two I2C nets and the AMYboard firmware masters that bus every boot;
   two masters is collisions. The board's own USB-serial reset circuit
   gives a solder-free way: on the six-pin `HOST` debug header (1 3V3,
   2 GND, 3 TXD, 4 RXD, 5 DTR, 6 RTS) jumper **pin 5 to pin 1** and
   **pin 6 to pin 2**, which switches Q2 on and holds EN low for as
   long as the jumpers stay. The alternative is a wire across the RST
   button, from its RESET pad to one of its ground pads.
4. **Check the bus before trusting anything**: `c_amy.i2c_scan()` must
   list 0x40, 0x48 and 0x58 (plus whatever pad is plugged in) and
   `c_amy.cv_present()` must read `(True, True)`. An empty scan is a
   wiring miss — the first attempt on this bench had the leads on the
   wrong J1 pins and read exactly that.

> **The v1.5's DAC needs a range write, and the driver does it.** The
> v1.5 production run carries a newer GP8413 batch that powers up in
> the wrong output range, so CV out spans -10..0 V and `cv_out(0)` sits
> at about -5 V at the jack. `amy_p4.c` writes the DAC's register 0x01
> = 0x11 at every start (volatile, and a no-op on v1.4's batch — see
> tulipcc bac39277), so a v1.5 and a v1.4 read the same here.

**Verified, 2026-09-17**, CV out 1 patched to CV in 1 with a cable and
swept from the prompt (`tulip.cv_out(v, 0)` then `tulip.cv_in(0)`):

| out (V) | -10 | -8 | -6 | -4 | -2 | 0 | 2 | 4 | 6 | 8 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| in (V) | -10.00 | -8.03 | -6.05 | -4.04 | -2.05 | 0.04 | 2.03 | 4.03 | 6.05 | 6.33 | 6.33 |

Within 50 mV across the whole range the ADC can read, and the flat
6.33 above +6 V is the ADS1015 saturating at raw 32752 -- its readable
window is about -10 V to +6.3 V (see CLAUDE.md's `cv_in` calibration
note), not a fault in the DAC. An unpatched CV in reads a steady
~1.1 V, which is the input stage's bias and moves the moment a cable
arrives.

**The full shell.** Set `TULIP_AMY_HW_SHELL 1` and `TULIP_AMY_HW_PROTO 0`
and wire a real AMYboard with its **S3 held in reset (EN low)** — 11
wires. Now the **PCM9211 is the I2S clock master** and the P4 is a
*slave* on its external 512·fs SCK: same pins (MCLK 20 / BCLK 21 /
LRCLK 22 in, DOUT 23, DIN 6), but MCLK is an **input**. `start()` probes
the PCM9211 and declines cleanly when no shell is wired. Ear-verified
2026-07-21.

Do not do both: the two setups disagree about who generates the clock,
which is exactly why `amy_hw.h` refuses to compile with both flags set.

---

## 6b. Gate in and gate out (optional)

CV's digital twin: one gate in and one gate out, on plain GPIO rather
than on the shell's I2C, so this needs no AMYboard. `python/gate.py` is
the whole software side.

| GPIO | direction | goes to |
|---|---|---|
| **2** | out | ULN2003A, the two-channel cascade |
| **3** | **in** | ULN2003A ch1's output, pulled up to 3V3 |

**The ULN2003A is there for the VOLTAGE, not for the inversion.** A
modular gate is a 5 V (often 10 V) signal and **the P4 is not 5 V
tolerant on any pin**, so neither jack may touch a GPIO directly. The
Darlington array solves both directions with one part: its inputs take
a 2.7 kΩ base resistor and stand off far more than logic, and its
outputs are open-collector to 50 V, so a pull-up picks whatever rail
the other side wants. The inversion is what that costs, and it is paid
once on the way in and twice on the way out.

```
GATE OUT  ---------------------------------------------- 5 V rail ----
                                    |                  |
                                   10k                2k2
                                    |                  |
  GPIO 2 ----> |1  IN1   OUT1  16|--+--> |2  IN2  OUT2  15|--+--[1k]--> TIP
               |                 |                          |
               |     ULN2003A    |                          `-- (jack)
               |   8 GND   COM 9 |
               `-----|------o----'          COM open: no inductive
                     |       (n/c)          load here to clamp
                    GND

    GPIO 2 low (or unconfigured -> input)  -> OUT1 off -> IN2 HIGH
                                           -> OUT2 ON  -> TIP LOW
    GPIO 2 high                            -> OUT1 on  -> IN2 LOW
                                           -> OUT2 off -> TIP pulled to 5 V

    Two inversions, so the jack follows the pin: OUT_INVERTS = False.
    And it idles LOW from power-on, before anything configures the pin,
    which is why gate.py never touches a GPIO at import.


GATE IN                                    3V3 ----
                                                  |
                                                 10k
                                                  |
  TIP --[diode]--> |3  IN3     ULN2003A  OUT3  14|--+----> GPIO 3
 (jack)             |                             |
                    |         8 GND               |
                    `-------------|---------------'
                                 GND

    no cable / gate low   -> OUT3 off -> GPIO 3 pulled HIGH by the 10k
    gate PRESENT (high)   -> OUT3 on  -> GPIO 3 pulled LOW

    One inversion, so a RISING gate is a FALLING edge at the pin:
    IN_INVERTS = True. The series diode blocks the negative half of
    anything a modular patch sends back down the cable.
```

Two consequences of that idle-high input worth reading twice: it is why
**36 and 37 are unusable here** (below), and it is why `cvgate` leaves
gate in unarmed until you press the button — an input with no cable on
it floats, and a floating pin with a soft interrupt on it generates an
edge every time it drifts past the threshold.

> **Which pull-up sits on which stage is inferred**, from the values on
> the bench (10k and 2k2) and from what each stage drives: the first
> only has to feed the next Darlington's base, the second has to source
> the jack. If yours is the other way round the logic above is
> unchanged — only the drive strength is — but it is worth a note back.

**Those two, because the header has almost nothing left.** Everything
free and safe on the P4X's J1 comes to exactly three pins — 2, 3 and
48 — once the panel, the radio, the SD card, I2S, MIDI, both I2C buses
and USB have taken theirs (§3 has the rest). 2 and 3 are the low-power
GPIOs and are interchangeable here; 48 is the one plain digital pin
with no second use, so it is held back for whatever wants a pin next.

**Do not reach for 36 or 37**, which are also on that header. They are
strapping pins, and gate in idles HIGH through its pull-up with no
cable plugged in — which is the exact state that reads as a boot-mode
change.

**Each direction's polarity is ONE FLAG in `gate.py`** —
`IN_INVERTS` and `OUT_INVERTS`, above — rather than arithmetic
somewhere, because the circuit is the thing most likely to change on a
bench and a backwards flag looks exactly like a jack that does not
work. Nothing else in the machine knows which way round either jack is
wired: `c_amy.gate_pin()` is told the polarity along with the number,
so the driver writing the pin per audio block reads the same two facts
from the same place.

**Check the pins before you solder.** Configure each as an input with
the internal pull-up and read it, then with the pull-down and read it.
An unconnected header pin follows the pull both times; one that
disagrees is driven by something else on the board and is not yours.

---

## 7. Flash it

### The prebuilt firmware

You don't need ESP-IDF for this, only
[esptool](https://docs.espressif.com/projects/esptool/) (`pip install
esptool`). Download
**[tulip2-esp32-p4x.zip](https://tulip2-firmware.vercel.app/tulip2-esp32-p4x.zip)**
(always the latest build, for chip revision v3.x) and unzip it. Then, from
that folder, with your board's serial port in place of `PORT`:

```bash
esptool.py --chip esp32p4 -p PORT erase_flash
```

```bash
esptool.py --chip esp32p4 -p PORT -b 460800 write_flash --flash_mode dio --flash_freq 80m --flash_size 16MB 0x2000 bootloader.bin 0x8000 partition-table.bin 0x10000 micropython.bin 0xC10000 drums.bin
```

**Erasing wipes any files on the board.** Do it the first time, on a board
that has held other firmware; to update a Tulip 2, run only the second
command and your files stay.

An older board with chip revision v1.x needs
[tulip2-esp32-p4.zip](https://tulip2-firmware.vercel.app/tulip2-esp32-p4.zip)
instead. `esptool.py -p PORT chip_id` prints the revision.

### Building it yourself

The two board revisions need **different IDF versions** and produce
**images that will not boot on the other board**.

| | board | IDF | CPU |
|---|---|---|---|
| `make esp32-p4x` | rev v3.x (P4X) | **v5.5.3** | 400 MHz |
| `make esp32-p4` | rev v1.x | v5.5.1 | 360 MHz |

```bash
git clone https://github.com/shorepine/tulip2
cd tulip2
make submodules   # not `clone --recursive` — see building.md
```

Clone ESP-IDF v5.5.3 to `~/esp/esp-idf-v5.5.3` (override with
`IDF_V3X=`), then once:

```bash
make esp32-p4-idf
```

Build and flash:

```bash
make esp32-p4x-flash PORT=/dev/cu.usbmodemXXXXXXX
```

And once per board, for gamma9001's drum banks:

```bash
make esp32-p4x-drums PORT=/dev/cu.usbmodemXXXXXXX
```

**A `sdkconfig` default only applies to a FRESH build directory.** After
changing one, delete `micropython/ports/esp32/build-TULIP_P4X/sdkconfig`
or the cached config silently wins — which has invalidated a whole
bisect here before now.

---

## 8. Bringing it up

In order, because each step rules out the one before it.

1. **It boots.** The panel lights, the banner prints, the on-screen REPL
   takes a prompt. If the screen is dark, re-read §2.
2. **Touch works.** Tap the task bar's **Apps** button and the launcher
   opens.
3. **The keyboard works.** Type at the prompt. Over serial, note that a
   *single* Ctrl-C only returns you to the on-screen prompt — it takes
   **two within 1.5 s** to reach the serial REPL.
4. **Audio out.** You should have heard a bleep at boot. Then:

   ```python
   import amy
   amy.send(synth=1, vel=1, note=60)
   ```

5. **MIDI, both directions, in one run.** Put a DIN cable from the
   FeatherWing's **OUT into its own IN**, then:

   ```python
   import midi
   midi.add(lambda m: print(m))
   midi.send(midi.cc_bytes(74, 100, chan=1))
   ```

   The message should come back byte for byte.

   **Reach for the loopback FIRST** if MIDI misbehaves. Chasing it the
   other way — into a USB interface, reading bytes off a monitor window
   — burned two wrong theories here and produced a reading that no
   analog fault could explain. The loopback removes the host, the
   interface and its parser from the path and leaves only the board.

   One thing to read correctly: **realtime and sysex come back empty and
   that is not a failure.** AMY routes those away from the handler a
   `midi.add` subscriber sits on.

6. **The benchmark.** `import bench` at the prompt. Compare against
   [BENCH.md](../BENCH.md) — that file has the numbers this bench has
   measured, and a board that is wired right but configured wrong tends
   to show up there rather than as a failure.

---

## 9. Traps worth knowing before you hit them

- **`.phy_clk_src` in the DSI bus config must stay 0.** On IDF ≥ 5.5.3
  `MIPI_DSI_PHY_CLK_SRC_DEFAULT` is a compatibility alias for the
  *legacy* PLL_F20M reference, which is illegal on rev v3.x silicon. It
  compiles, and then `abort()`s in the HAL with no message. Cost a boot
  loop here.
- **The panel refresh differs by revision** — 60.4 Hz on v3.x against
  69.7 on v1.x, because the PHY PLL reference is XTAL rather than
  PLL_F20M. Never hardcode it; `surfer.frame_rate()` returns what was
  measured.
- **A driver that reopens the serial port in a loop straps the board
  into DOWNLOAD mode.** `esptool.py -p <port> run` gets it back.
- **The FreeRTOS tick is 250 Hz and both ends of that range are wrong.**
  1 kHz costs ~2 ms of every frame; 100 Hz makes a tick longer than an
  AMY block and the audio clicks. Do not "tidy" it.
- **The device boot path has no test.** Everything in `make test` runs on
  the desktop, so anything the unix port has and the esp32 port does not
  will pass the whole suite and then fail on the glass — `os.getenv` did
  exactly that. When touching code that runs before the console exists,
  the only check is a flash.

---

*Pins: `drivers/amy_p4.c`, `drivers/i2c_shell.h`, `drivers/port_p4.c`,
`drivers/usb_input.c`, `drivers/qwstpad.c`. Setup selection:
`drivers/amy_hw.h`. Measurements: [BENCH.md](../BENCH.md). Everything
else: [CLAUDE.md](../CLAUDE.md).*
