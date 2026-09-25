# Elecrow prototype — tulip2 / AMYboard 2 hardware

The brief sent to Elecrow, kept here for reference as they start work.
They are building the first tulip2 prototypes (August 2026).

We'll prototype both **amyboard2** and **tulip2** at the same time via a
tulip2 prototype that can also run amyboard2 firmware.

## Base: the 9.0" CrowPanel

Their 9.0" 1024x600 CrowPanel Advanced:
https://www.elecrow.com/crowpanel-advanced-9inch-esp32-p4-hmi-ai-display-1024x600-ips-touch-screen-wifi-6-support.html

Except:

* **ESP32-P4X** (it must be the P4X / 3.x revision **P4NRW32**)
* **32MB SPI flash** instead of 16MB
* No camera or connection for one
* No microphones or speakers or i2s chips/amps for them — we have our
  own audio
* None of the extra wireless modules (other than the C6 for wifi) or
  footprints for them
* Add a **4 port USB hub chip** like CH334F connected to the FS USB host
  port on the P4X — pins 26/27 — with two host-powered FS USB-C ports on
  the board and header pins for the other two to connect to internal
  devices.
  **A NOTE ON HOW MANY DEVICES THAT PORT CAN ACTUALLY DRIVE (2026-09-11).**
  The P4X's Full-Speed OTG controller has EIGHT host channels, fixed in
  the silicon (the DWC core reports it in GHWCFG2; ESP-IDF only reads
  it), and ESP-IDF's host stack spends one channel per pipe for the
  pipe's whole life: every device's control pipe plus every claimed
  endpoint. The hub itself costs two (control + its interrupt IN), a
  keyboard two, a mouse two, and a USB-MIDI device with IN and OUT
  three. Measured on the bench: hub + keyboard + mouse + a Minilab is
  nine, and the last to enumerate is refused (`No more HCD channels
  available`); the firmware now drops the mouse in favour of the MIDI
  device and says so in settings. So **two devices plus the hub is the
  honest budget** unless IDF's HCD grows per-transfer channel
  scheduling (Linux's dwc2 does this; IDF's does not). If that never
  changes, a 2-port hub is the truthful part for the FS port — four
  ports would advertise a capacity the silicon has not got. The HS OTG
  has sixteen channels but is the gadget port, and IDF has no
  Transaction Translator, so a HS hub there could not carry FS devices.
* We don't need the UART1, or UART3-IN jacks

## Plus: the AMYboard 1.5 analog section

Then add in everything in the original AMYboard 1 schematic (v1.5):
https://github.com/shorepine/tulipcc/tree/main/docs/pcbs/amyboard

Except:

* From AMYboard 1.5, remove the MCU, SD card, I2C jacks, and 10-pin
  power connector (along with 12V_IN and 3V3_IN)
* From AMYboard 1.5, remove the jacks and replace with an **8 pin board
  header** for: S/PDIF in, out, CV 2 in, CV 2 out

This is a net **6 x 3.5mm jacks** along the side of the board, and the
two new USB ports. We keep the CrowPanel's existing I2C, USB2 OTG,
USB/UART, battery port, GPIO header, and sd card slot.

## Resulting Tulip2 / AMYboard2 feature set

* 4 port USB host: two exposed, two internal (for keyboard, USB MIDI,
  joystick, mouse) — but see the channel note above: the FS controller
  drives at most two of those at once beside the hub, so a 2-port hub
  may be the right part
* 1 port USB gadget port: tinyusb combined CDC/serial, MIDI, maybe audio
* 1 port USB serial programming port with DTR/RTS, JTAG
* I2C jack
* GPIO header with anything unused
* 4-bit microSD card slot (faster than amyboard)
* 32MB SPI flash & 32MB RAM
* 1024x600 MIPI DSI screen — may move to a different size
* Battery port & charger circuit
* All AMYboard ports: external MIDI in/out, external CV in/out, line
  in/out. On internal headers: S/PDIF, CV2 in/out
* 10vpp dip switches

## AMYboard schematic todo

* New resistors for -5..5v ADS1015:
  * Change R6 and R20 from 13.1k to **25.5k**, and R8 and R21 from 10k
    to **16.2k**
* Remove the MIDI GND thing:
  https://github.com/shorepine/tulipcc/issues/1198

## Addendum (Sept 2026): buffer the external I2C jack with a TCA4307

Add a **TI TCA4307** hot-swap I2C buffer between the internal I2C bus
and the board's external I2C jack (the CrowPanel jack we're keeping).
Datasheet: https://www.ti.com/product/TCA4307

### Why

Field failure on AMYboard 1: users chain Grove/Qwiic accessories off
the jack, and nearly every accessory board ships its own 10k pull-up
pair. Three accessories in parallel with the on-board 5.1k pull-ups
drops the effective pull-up to ~2.5k, and weak open-drain devices —
the SH1107 OLED is the known worst case — can no longer sink enough
current to make a valid logic low. Symptom: encoders still enumerate,
the OLED disappears from the bus. Scope-verified (SDA low level rises
out of spec), and verified fixed by an inline TCA4307 breakout: every
accessory combination that previously failed works behind the buffer.

The buffer splits the bus into two segments, each with its own drive
budget: internal devices never see the external loading, and external
devices get the buffer's strong drivers instead of each other's.

### Implementation

* **IN side** (SDAIN/SCLIN): internal I2C bus, keeping the existing
  internal pull-ups.
* **OUT side** (SDAOUT/SCLOUT): the external I2C jack, with its own
  **4.7k pull-up pair to 3.3V** on the jack side of the buffer (the
  TCA4307 requires pull-ups on both sides). This orientation matters —
  follow the datasheet's system-side/connector-side convention.
* **EN**: route to a spare P4 GPIO with a pull-up to 3.3V (so it
  defaults enabled). Lets firmware disconnect and reset a stuck or
  shorted external bus without touching internal devices. Tie high if
  no GPIO is available.
* **READY** (open-drain): route to a spare GPIO if one is free — lets
  firmware report whether the external segment is up (useful for our
  I2C diagnostics). Otherwise leave NC.
* 3.3V supply; tiny package (VSSOP-8/SOT), ~$1 part.

### Notes

* The buffered side regenerates lows with a small static offset
  (~0.4–0.5V, still within I2C VIL). This is normal for this buffer
  family; the one constraint is **do not cascade a second offset-type
  buffer** in series on the same segment.
* The TCA4307 also gives us stuck-bus auto-disconnect and hot-swap
  glitch protection for free, which is exactly what a user-facing jack
  should have.
* Internal-only I2C devices (codec, CV DAC, ADC, touch) stay on the
  IN side, unbuffered — no change to their section of the schematic.
