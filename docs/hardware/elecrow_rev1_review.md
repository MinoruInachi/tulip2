# Elecrow first schematic — review against our brief

`elecrow_tulip2_schematic_2026-10-08.pdf` ("ESP32 P4-Advance HMI Display
9.0", one A0-ish sheet), received 2026-10-09 with a Creo STEP of the
board assembly (`esp32-p4_display_9_0_inch_tulip-II.stp`, 50 MB, not
committed). Checked against [`../elecrow_prototype.md`](../elecrow_prototype.md)
(the brief) and against the pins our drivers use today.

## Matches the brief

| | |
|---|---|
| SoC | ESP32-P4NRW32X (P4X, 32 MB PSRAM) |
| Flash | ZD25Q256 — 256 Mbit = 32 MB |
| Camera | CSI pins unconnected, no camera connector |
| Mics / speaker amp | none in the schematic (but see silkscreen, below) |
| Radio | ESP32-C6 only, over SDIO on GPIO 14-19 — the same pins the P4X EV board's hosted preset uses |
| USB hub | CH334F on the FS host pins (GPIO 26 DM / 27 DP), two USB-C ports (J6, J8) + 2x4 header H2 for ports 3/4, SX1308 boost + CH217A current limit on VBUS |
| USB gadget | P4 HS DM/DP (pins 49/50) to its own USB-C |
| USB serial | CH340K on its own USB-C, auto-reset/boot via UMH3NTN |
| Jacks | six 3.5 mm: MIDI in (J10), MIDI out (J4), CV in (J9), CV out (J11), line in (J19), line out (J18) |
| Internal header | H1 2x4: S/PDIF in, S/PDIF out, CV in 2, CV out 2 |
| ADS1015 dividers | 25.5k / 16.2k on both CV inputs — the -5..+5 V change asked for |
| MIDI GND | J10's sleeve is unconnected and there's a bridge (U12) ahead of the H11L1 — issue tulipcc#1198 handled |
| Audio | PCM9211 @0x40 (ADC + S/PDIF), PCM5101 DAC, GP8413 @0x58, ADS1015 @0x48, TL074 output stage, ±12 V rails (HX3608 boost + LDO/charge pump), 10vpp DIP switch J20 |
| Kept | battery charger (TP4056) + power switch, I2C jack, 24-pin GPIO header, microSD |

## Problems / questions for Elecrow

1. ~~No TCA4307.~~ **Accepted as is (2026-10-09).** The AMYboard 1
   failure came from one bad OLED module, not from the bus design.
2. **microSD is wired 1-bit.** Only SD1_D0 / SCK / CMD reach the P4
   (GPIO 39 / 43 / 44). GPIO 40-42, the IOMUX slot-0 D1-D3 pins, were
   used for RESET_TP, LCD_RESET and INT_TP. The brief says 4-bit. Ask
   them to move those three signals (e.g. to 47/48/a header pin) and
   wire D1-D3 to 40-42. **Requested** in
   [`elecrow_rev2_requests.md`](elecrow_rev2_requests.md).
3. **Silkscreen still shows a mic icon, a speaker icon and "SPK-R"** on
   the render, and GPIO30 is labelled `AUDIO_OUT_SD` (an amp shutdown
   pin). There's no amp in the schematic. Are these leftovers, or is
   there an amp/connector on the PCB that isn't in this PDF?
4. **No gate jacks.** They weren't in the brief; requested in
   [`elecrow_rev2_requests.md`](elecrow_rev2_requests.md) (GPIO47 out, 48 in). If we want the
   ULN2003 gate in/out from the bench, now is the time to ask. GPIO 47
   and 48 are unconnected, and 2-5 and 49-54 go to the header.
5. **Hub size.** It's a 4-port CH334F. The brief's 2026-09-11 note says
   the FS controller's 8 channels drive about two devices next to the
   hub. Keep 4 ports (it's fine for two in use at once), or ask for a
   2-port part. Not a blocker.
6. **Leftover AMYboard power switching** (raised by Dan): the board's only
   inputs are USB VBUS or the LiPo, so VDD5V is 4.6 V or 3.4–4.2 V. D021, the
   series D028+D030, Q14 and the second 3.3 V buck (MT2492) are AMYboard's
   12V_IN / 3V3_IN selection with nothing left to select. The series pair
   would starve the buck on battery. Requested in
   [`elecrow_rev2_requests.md`](elecrow_rev2_requests.md) §3.
7. Cosmetic: PCM5101 carries an "address 0x48" note (it has no I2C).
   The note was probably copied from the ADS1015.

## Firmware changes this board will need (ours, not theirs)

P4 pin map from the sheet:

| GPIO | net | today (P4X EV bench) |
|---|---|---|
| 0/1 | 32.768 kHz crystal | — |
| 2-5 | header P4_IO2..5 | gate out/in on 2/3; panel backlight/reset on 4/5 |
| 6-10 | NC | I2S DIN on 6 |
| 11 | MIDI_IN | 46 |
| 12 / 13 | MIDI_A_OUT / MIDI_B_OUT (TRS type A / B, 22R each) | one TX on 47 |
| 14-19 | C6 SDIO (D3..D0, CLK, CMD) | same |
| 21 / 22 / 23 / 24 / 25 | I2S LRCK / SCLK / SDOUT / MCLK / SDIN1 | 22 / 21 / 23 / 20 / 6 |
| 26 / 27 | FS USB DM / DP → CH334F | same |
| 28 | CH334F_RESET | — |
| 29 / 31 | LCD_BK_POWER / LCD_BK_EN | 4 |
| 30 | AUDIO_OUT_SD (?) | — |
| 32 | C6_EN | 54 (hosted reset pin in sdkconfig.wifi) |
| 33 / 34 | UART3 TX/RX | — |
| 35 / 36 | SPI_BOOT / DOWNLOAD_BOOT (to C6) | — |
| 37 / 38 | UART0 TX/RX (CH340) | same |
| 39 / 43 / 44 | SD D0 / CLK / CMD (1-bit, see above) | 4-bit on 39-44 |
| 40 / 41 / 42 | touch reset / LCD reset / touch int | — / 5 / — |
| 45 / 46 | I2C1 SDA / SCL — the ONE bus | shell 32/33 on ctrl 0, touch 7/8 on ctrl 1 |
| 47 / 48 | NC | — |
| 49-54 | header P4_IO49..54 | — |

- **One I2C bus for everything.** Touch and the shell chips share
  45/46, so `i2c_shell.c` must own that bus and `port_p4.c`'s touch has
  to ask it for a device rather than creating controller 1.
- MIDI moves to 11/12/13. Two outputs mean one is UART TX and the other
  is held as the current source (swap them for type A/B), the way
  AMYboard did. Check tulipcc's amyboard pins.
- I2S is the AMYBOARD_SHELL arrangement (P4 slave on PCM9211 clocks),
  on new pins.
- Wi-Fi: hosted reset pin 54 → 32.
- Panel, backlight and touch pins all change. It's 1024x600, so
  `PANEL=normal` timing may carry over if it's the same EK79007 panel
  (ask which panel/controller).
- Flash is 32 MB, so we need a new partition table. That would end
  "16 MiB is fully allocated".
