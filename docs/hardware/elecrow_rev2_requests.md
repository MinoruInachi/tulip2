# Requests for Elecrow: gate jacks, 4-bit microSD, power cleanup, case and Eurorack prep, silkscreen

For the "ESP32 P4-Advance HMI Display 9.0 (TULIP)" schematic dated
2026-10-08.

## 1. Add two gate jacks (gate in, gate out)

Two more 3.5 mm jacks, the same part as the existing six (J4/J9/J10/J11/J18/J19),
placed next to them on the same edge. These carry modular-synth gate and trigger
signals (0 V = off, +5 V or more = on). Use **one ULN2003A** for both
directions: the ESP32-P4 is not 5 V tolerant, and the Darlington array
protects the pins in both directions. This is the circuit we have
working on our bench.

| P4 pin | signal | notes |
|---|---|---|
| **GPIO47** | GATE_OUT_IO (output) | unconnected on the current schematic, not a strapping pin |
| **GPIO48** | GATE_IN_IO (input) | unconnected on the current schematic, not a strapping pin |

### Gate out (two ULN channels in cascade, so the jack follows the pin)

```
                         VDD5V                VDD5V
                           |                    |
                          R1 10k               R2 2.2k
                           |                    |
 GPIO47 -------- IN1 (1)   OUT1 (16) --+-- IN2 (2)   OUT2 (15) --+-- R3 1k --+-- J_GATE_OUT tip
                                                                             |
                                                                         D1 TVS (ESD, 5V, same
                                                                         part as other jacks) to GND
 ULN2003A U_G:  pin 8 GND -> GND
                pin 9 COM -> leave unconnected
 J_GATE_OUT sleeve -> GND
```

- GPIO47 low (or still unconfigured at power-on): OUT1 off, so IN2 is
  pulled high, OUT2 is on, and the jack sits at **0 V**.
- GPIO47 high: OUT1 on, so IN2 is low, OUT2 is off, and the jack is
  pulled to **+5 V** through R2 + R3.
- The output must be **low from power-on**. Please do not add a
  pull-up on GPIO47.

### Gate in (one ULN channel)

```
                                                       +3V3
                                                         |
                                                       R4 10k
                                                         |
 J_GATE_IN tip --+-- D2 1N4148 (anode at jack) -- IN3 (3)   OUT3 (14) --+-- GPIO48
                 |                              |
              D3 TVS to GND                  R5 100k to GND
 J_GATE_IN sleeve -> GND
```

- No cable, or gate low: OUT3 is off, so GPIO48 reads **HIGH**
  (pulled up by R4 to **3.3 V, not 5 V**).
- Gate high (+3 V to +12 V): OUT3 is on, so GPIO48 reads **LOW**.
- D2 blocks negative voltages coming back from the patch cable. R5
  holds IN3 off when nothing is plugged in. The ULN2003A already has
  its own 2.7 k base resistor on each input.

### BOM (additions)

| ref | part | qty |
|---|---|---|
| U_G | ULN2003A (SOIC-16) | 1 |
| J_GATE_IN, J_GATE_OUT | 3.5 mm jack, same as J4/J9 | 2 |
| R1, R4 | 10 kΩ 0402/0603 | 2 |
| R2 | 2.2 kΩ | 1 |
| R3 | 1 kΩ | 1 |
| R5 | 100 kΩ | 1 |
| D2 | 1N4148WS | 1 |
| D1, D3 | ESD TVS, same as on the other jacks | 2 |

ULN2003A channels 4–7 (pins 4–7 / 13–10) are unused: tie the inputs
4–7 to GND and leave the outputs unconnected.

If there's no room on the edge for two more jacks, putting
GATE_IN/GATE_OUT/GND on a 3-pin internal header is acceptable, but
jacks are preferred.

## 2. microSD must be 4-bit (current schematic is 1-bit)

At the moment only SD1_D0 (GPIO39), SD1_SCK (GPIO43) and SD1_CMD
(GPIO44) reach the P4. DAT1, DAT2 and CD/DAT3 on the card connector J5
are only pulled up, not connected to the P4. We need **4-bit SDMMC on
the P4's slot-0 IOMUX pins**:

| card pin | P4 pin |
|---|---|
| CLK | GPIO43 (as now) |
| CMD | GPIO44 (as now) |
| DAT0 | GPIO39 (as now) |
| **DAT1** | **GPIO40** |
| **DAT2** | **GPIO41** |
| **DAT3 / CD** | **GPIO42** |

Keep the existing 10 k pull-ups on all four data lines and CMD.

GPIO40/41/42 currently carry RESET_TP, LCD_RESET and INT_TP. Please
move those three to free GPIOs. Suggested:

| signal | from | to |
|---|---|---|
| LCD_RESET | GPIO41 | **GPIO49** (take it off the 24-pin header) |
| RESET_TP | GPIO40 | **GPIO53** (take it off the 24-pin header) |
| INT_TP | GPIO42 | **GPIO54** (take it off the 24-pin header) |

Any other free, non-strapping GPIO is fine for these three. Please tell
us which ones you use. Please avoid GPIO 34–38, the strapping pins.

## 3. Remove the leftover AMYboard power-input switching

The board has one power input path:

    USB VBUS (UART0 USB-C or USB2.0 USB-C, diode-OR D10/D007)
      or LiPo (VBAT, via Q3 XR65P02D when no USB)
      -> VCC5V -> power switch SW1 / Q5 -> VDD5V

So VDD5V is about 4.6 V on USB and **3.4–4.2 V on battery**. On
AMYboard 1 the analog section could also be powered from a 12 V input
or a 3.3 V header pin, and the parts that chose between those sources
were copied over. There is nothing left for them to choose between.
They make the schematic misleading, and two of them cost real voltage
headroom on battery.

| part | what it was on AMYboard | here | change |
|---|---|---|---|
| D021 (SS34) VDD5V → VPWR | OR with 12V_IN | single source; just drops ~0.4 V before the HX3608 boost | replace with 0 Ω (or keep only if you want reverse protection) |
| D028 + D030 (SS34, in **series**) VDD5V → MT2492 VIN | OR with 12V_IN | ~0.8 V drop; on battery leaves ~2.9 V into a 3.3 V buck, which **will drop out** | remove both |
| Q14 P-FET (DMP4065SQ) + R255, VDD_3V3 ↔ +3V3 | selects external 3V3_IN vs on-board buck | VDD_3V3 is generated on this same board (RY3420), so this just ties two 3.3 V regulators together | remove |
| MT2492 buck (L8, D031, R265/R266/R270, C187/C240/C242) making +3V3 | AMYboard's own 3.3 V | duplicate of VDD_3V3 | **preferred:** delete and connect +3V3 to VDD_3V3 if the RY3420 (2 A) has margin for the audio digital load (PCM9211, PCM5101 DVDD, H11L1, GP8413 logic, ADS1015 is on A3V3). Otherwise keep the MT2492 fed straight from VDD5V with no diodes and no Q14 |

Keep the analog rails as they are: the HX3608 boost to 13.5 V, ±12 V
(LDK320 / SGM2209), and A5V / A3V3 from the 78L05 / 78L33. Those are
the clean supplies for the CV and line stages. Please confirm the
HX3608 still regulates with VIN down to ~3.4 V (battery nearly empty).

## 4. Small changes now for a handheld case and a Eurorack mount

We plan a molded case for this board: the screen in a bezel, two grips
below the screen (an analog stick in the left grip, four buttons in the
right), a 1S LiPo and a fold-out kickstand in the back shell, and a small case PCB along the
bottom with a CH32V003 that reads the stick and buttons over I2C
(address 0x5A). The kickstand only affects the back shell and needs
nothing from the board.

We also plan to mount the same board in a Eurorack case. It goes on the
**front** of a 48 HP x 3U plate, screen out, on standoffs through the
four corner holes, powered from the rack's +12 V through a small
adapter.

These changes make both possible without another board spin. "Left" and "right" below are **as seen from the
front (screen side)**.

1. **Case connector.** Add a 6-pin JST-SH (1.0 mm, e.g.
   SM06B-SRSS-TB) on the back side, on the **bottom edge, centered**,
   opening toward the bottom edge:

   | pin | net |
   |---|---|
   | 1 | VDD_3V3 |
   | 2 | SDA (I2C1, 3.3 V side, same bus as the touch and audio chips) |
   | 3 | SCL |
   | 4 | GND |
   | 5 | CASE_INT → **GPIO52**, 10 kΩ pull-up to 3V3 |
   | 6 | CASE_AUX → **GPIO51** (spare; e.g. a home or power button in the case) |

2. **microSD slot must open on a side edge, not the bottom edge.** Its
   opening is currently on the bottom edge, at the bottom-right corner
   seen from the front. The right grip attaches there, so the card
   could not be inserted with the case on. Please rotate it so it opens
   on the **right edge** (with the audio jacks) or on the **top edge**.
3. **Battery.** Keep the 2-pin JST-PH 2.0 battery connector, on the back
   near the bottom edge, and mark + and − on the silkscreen. The case
   battery will be a protected 1S LiPo pouch of about 4000–5000 mAh.
   The TP4059 at R16 = 2 kΩ charges at about 500 mA, which is a ~10 hour
   charge. If thermals allow, please use a charger capable of 1 A
   (e.g. TP4056 with a 1.2 kΩ PROG resistor).
4. **Battery level for the software.** The STC8H1K08 already reads
   ADC_VBAT and the charge status, and it is on I2C. Please send its
   **I2C address and register map** (or its firmware source) so Tulip
   can show the battery level. Please confirm it does not use address
   0x5A.
5. **Mounting.** Keep the four corner holes. Add **two more M2.5 holes
   on the bottom edge**, about 40 mm in from each side, so the case can
   clamp the board next to the grips. Keep every edge connector (USB-C,
   jacks, I2C jacks, power switch, microSD) flush with the board
   edge, so the case needs only simple cut-outs.
6. **External 5 V input (for a Eurorack mount).** Add a 2-pin JST-XH
   (2.5 mm) "5V_EXT" connector on the back. Please use a different
   type from the battery connector so the two cannot be swapped. Feed it into VCC5V through a
   third SS34, alongside the two USB VBUS diodes D10/D007. Also feed it
   into VCC5V_IN through a third 1N5817, alongside D11/D008, so the
   battery path (Q3) switches off when it's present. This is a single
   extra input on the existing diode-OR, not the old AMYboard 12 V
   switching. A Eurorack adapter then powers the board from +12 V
   through a small buck converter. Please put this connector on the back
   near the middle of the board, so its cable can pass straight through
   a slot in the Eurorack plate.
7. **Keep the board outline at or under 222.7 x 130.4 mm.** The rev 1
   size works for both the case and Eurorack. Eurorack
   rows sit 133.35 mm apart, so the height must stay under about 133 mm
   to clear the rows above and below. Keep the four corner holes in
   their rev 1 positions, so the same standoffs work in both.
8. **3D model.** When the rev 2 layout is done, please send the STEP
   file again. We will design the case and the Eurorack plate from it.

## 5. Silkscreen: Tulip 2 branding instead of CrowPanel

**Remove** these from the silkscreen (as seen on the rev 1 3D render):

- the CrowPanel logo and the word "CrowPanel"
- the "LVGL Ready" logo
- the speaker icon next to the audio jacks, the microphone icon near the
  I2C jacks, and the "SPK-R" label by the microSD slot (this board has
  no speaker or microphone)

**Add**, in the place where the CrowPanel logo and name are now:

![Tulip 2 logo](tulip2_logo_silkscreen.svg)

The Tulip 2 logo from the attached file **`tulip2_logo_silkscreen.svg`**
(a single-colour outline, made for silkscreen), about **12 mm tall**,
with the words **Tulip 2** to its right in a plain sans-serif. The text
cap height should be about half the logo's height. The SVG uses
stroked paths with a stroke width of about 0.6 mm at 12 mm tall. If your
tools need filled shapes, please convert the strokes to outlines.

**Please ask us before changing** the "ESP32 P4-Advance HMI Display 9.0
V2.0", SKU, Model and FCC ID lines, and the RoHS, CE and FCC marks.
Those belong to the CrowPanel's certification and may not apply to
this board.
