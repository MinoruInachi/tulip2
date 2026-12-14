# Case PCB (the grips board): stick, four keys, CH32V003

One U-shaped board, 222.0 x 53.1 mm, that sits under the main board: a strip across the chin and
a lobe in each grip. It copies the circuit of the NULLLAB mini-joystick module that
`drivers/minijoy.c` already reads at I2C 0x5A, with the same MCU pins, and plugs into the main
board's case connector (U26) with a 6-wire JST-SH cable.

```
freecadcmd case.py                    # writes out/case_pcb.json: outline, holes, part positions
<KiCad's python3> gen_pcb.py          # writes pcb/tulip2_case.kicad_pcb
```
KiCad's Python is `/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3`.
The board is **placed and netted but not routed**. Open it in KiCad, finish the stick footprint,
route, and pour ground. It is drawn as seen from the front of the case: front copper carries the
stick and keys, back copper everything else.

## What NULLLAB publishes, and what it does not

Their repo (github.com/nulllaborg/mini-joystick-module) has the schematic as a PDF, a 3D model
and an Arduino host library. It has **no firmware, source or binary, no PCB files, no part number
for the stick, and no licence**. So this board needs its own firmware: about 150 lines for a
CH32V003 that answers the same registers. Nothing is written yet.

## Circuit

| Net | CH32V003F4P6 (TSSOP-20) | Goes to |
|---|---|---|
| +3V3 | 9 VDD | J1.1, stick pots, pull-ups, C1 100n, C2 10u |
| GND | 7 VSS | J1.4, stick pots and switch, one side of every key |
| SDA | 11 PC1 | J1.2 (R6 4k7 pull-up, not fitted: the main board has them) |
| SCL | 12 PC2 | J1.3 (R7, not fitted) |
| INT | 13 PC3 | J1.5, CASE_INT, GPIO52. New: the module has no interrupt |
| AUX | none | J1.6, CASE_AUX, GPIO51, to test pad TP1 |
| JOY_X | 6 PA2 | stick X wiper |
| JOY_Y | 5 PA1 | stick Y wiper |
| JOY_SW | 14 PC4 | stick click, R5 4k7 pull-up. To TP2 until the footprint has its switch pins |
| BTN_A | 19 PD2 | top key, R1 4k7 pull-up |
| BTN_B | 3 PD6 | right key, R2 |
| BTN_C | 2 PD5 | bottom key, R3 |
| BTN_D | 4 PD7 | left key, R4. PD7 is also NRST: the firmware must turn reset off in the option bytes |
| LED | 8 PD0 | R8 2k, D1 |
| SWIO | 18 PD1 | J2.3, programming with a WCH-LinkE |
| TX | 10 PC0 | J2.4, debug |

J1 is a JST SM06B-SRSS-TB with U26's pinout: 1 3V3, 2 SDA, 3 SCL, 4 GND, 5 INT, 6 AUX. The cable
must join pin 1 to pin 1; many ready-made JST-SH cables are crossed. J2 is four 2.54 mm pads:
GND, 3V3, SWIO, TX.

The module uses the QFN-20 version of the MCU. This board uses the TSSOP-20, which is the same
chip and easier to solder.

## Parts and heights (off the module's 3D model)

| Part | What | Height above the PCB |
|---|---|---|
| Keys | 12 x 12 mm SMD tact, 7.3 mm tall (C&K PTS125SM73 fits the footprint), round caps 13.9 mm | cap top 12.2 |
| Stick | PS2-style 10k thumbstick with click, through-hole, 13.2 mm square body | body 10.7, cap top 21.0, cap 18.3 mm across |

The PCB's front face is 10.2 mm behind the case's front, so the key caps stand 2 mm proud and
**the stick stands 10.8 mm proud**. That is what this stick is; a low-profile one would need a
different part and firmware scaling, not a different circuit.

## Not done

- **The stick's footprint is a placeholder.** Its six pot pins are placed from the module's 3D
  model (8.1 mm from centre, 2.5 mm pitch). Its four switch pins and four mounting lugs are not:
  take them from the datasheet of the stick you buy.
- **Routing**, and a ground pour.
- **Firmware** for the CH32V003.
- **Four courtyard overlaps** between neighbouring keys are expected: the diamond is the module's
  own 12.25 mm radius, which leaves 0.25 mm between switch bodies. Raise `KEY_R` in `case.py` for
  more room.
