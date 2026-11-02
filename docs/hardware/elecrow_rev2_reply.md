# Reply to Elecrow: rev 2 schematic and 3D drawing (2026-10-13)

For "ESP32-P4_Display_9.0_inch_TULIP_CC_1_2026-10-13" and the
Requirements Confirmation Sheet.

Thank you. We checked the new schematic against our rev 2 requests, and
nearly everything is done the way we asked. The items below are what we
confirm, what we would still like changed, and two questions.

## 1. Confirmed, no changes needed

| item | what we checked |
|---|---|
| Gate out (J22) | GPIO47 → U13 1B; 1C (OUT1) → 2B (IN2), with R134 10 kΩ to VDD5V; 2C (OUT2) with R139 2.2 kΩ to VDD5V → R127 1 kΩ → jack tip; E1 TVS. No pull-up on GPIO47. Correct. |
| Gate in (J23) | Jack tip → D24 1N4148WS (anode at jack) → U13 3B, R132 100 kΩ to GND, E2 TVS; 3C → GPIO48 with R129 10 kΩ to **+3V3**. Correct. Using a 15 V TVS (RLSD32A151C) on gate in is a good change: gates can be up to 12 V. |
| microSD 4-bit | D0–D3 on GPIO39–42, CLK GPIO43, CMD GPIO44, 10 kΩ pull-ups kept. Correct. Card detect on GPIO8 is welcome. |
| Moved signals | INT_TP → GPIO6, RESET_TP → GPIO7, LCD_RESET → GPIO30. Accepted. |
| Power cleanup | D021, D028, D030, Q14 and R255 removed; VDD5V feeds the HX3608 directly; MT2492 fed from VDD5V with no diodes. Correct. Thank you for confirming the HX3608 works at 3.4 V. |
| 5V_EXT input | D25 (SS34) into VCC5V and D26 (1N5817) into VCC5V_IN. Correct. U27 (HX 2.54 mm 2-pin, latching) is fine: it cannot be confused with the PH2.0 battery connector. |
| Case connector | U26 SM06B-SRSS-TB with pins 1 VDD_3V3, 2 SDA, 3 SCL, 4 GND, 5 CASE_INT (GPIO52), 6 CASE_AUX (GPIO51). Correct. R142 2 kΩ on CASE_INT instead of 10 kΩ is fine. |

## 2. Case connector: please keep the JST-SH, no USB-C needed

About the note "Enclosure connector: we have used a USB-C connector
before" and the photo of the panel-mount cable:

The case connector does **not** go through the case wall. It connects
the main board to a **small board inside the case** (the grips board
with the stick and buttons), with a short 6-wire JST-SH cable. Nothing
is plugged in from outside. So **please keep U26 (SM06B-SRSS-TB)
exactly as it is on the schematic**, and do not change it to USB-C. We
will make the cable ourselves.

## 3. Question: battery charge current

U2 is now a TC4059 (up to 1 A), but the PROG resistor R16 is 1.7 kΩ.
On rev 1, R16 = 2 kΩ gave about 500 mA. If the TC4059 uses the same
formula, 1.7 kΩ gives only about **590 mA**.

We would like about **1 A** if the board's thermals allow it (the
battery will be about 4000–5000 mAh). Please check the TC4059
datasheet and set R16 for 1 A (about 1.0 kΩ if the formula is the
same). If 1 A is too hot for the layout, please tell us what current you
recommend.

## 4. Small schematic changes

1. **U13 unused inputs.** Pins 4, 5, 6 and 7 (4B–7B) are floating.
   Please tie them to GND. Leave the outputs 10–13 unconnected.
2. **Old text at the ADS1015.** U20 AIN3 (pin 7) has the text
   "GATE_IN" next to it, but AIN3 is connected to GND. The electrical
   connection is fine; please delete the text so nobody thinks the gate
   input goes to the ADC.

## 5. 3D drawing: positions and orientations

We confirm these positions:

| part | position in the drawing | OK? |
|---|---|---|
| Audio / CV / gate jacks and microSD ("TF") | together on one long edge | ✓ |
| Two new M2.5 holes | bottom edge, about 40 mm in from each side | ✓ |
| Battery connector J3 (PH2.0) | bottom edge, near the right-hand hole | ✓ |
| Case connector U26 (JST-SH) | bottom edge, centred | ✓ |
| USB-C connectors (UART0, USB2.0, USB2, USB1) and power switch | the other long edge | ✓ |
| BOOT / RESET buttons | top edge | ✓ |
| 5V_EXT (U27) | top edge, near the I2C jacks | ✓ (top edge is fine for us, no need to move it to the middle) |
| Four corner holes | same positions as rev 1 | ✓, please keep them |

Please confirm these three orientations, which we cannot see clearly in
the render:

1. **microSD:** the card is inserted from the **jack edge** of the
   board, with the slot opening flush with that edge.
2. **Case connector U26:** the cable opening faces the **bottom edge**.
3. **Battery connector J3:** the cable opening faces the **bottom edge**.

Once these are confirmed you can start the PCB layout. When the layout
is done, please send the **STEP file** so we can design the case and
the Eurorack plate.

## 6. Silkscreen

The CrowPanel branding is gone and the Tulip 2 logo is in. Thank you.
In the render the logo looks like a **filled white box** with the logo
inside it. Please use the **outline only** from
`tulip2_logo_silkscreen.svg`, with no box around it. The words
"Tulip 2" should be about **half the height** of the logo.

Please send a silkscreen preview (top and bottom) with the layout.

## 7. Still waiting for

- The **STC8H1K08 I2C address and register map** (or firmware source),
  for the battery level. Please also confirm it does **not** use I2C
  address **0x5A**, which our case board uses.
