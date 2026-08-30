# Elecrow prototype — tulip5 / AMYboard 2 hardware

The brief sent to Elecrow, kept here for reference as they start work.
They are building the first tulip5 prototypes (August 2026).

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
  devices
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

## Resulting Tulip5 / AMYboard2 feature set

* 4 port USB host: two exposed, two internal (for keyboard, USB MIDI,
  joystick, mouse)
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
