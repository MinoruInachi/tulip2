# Tulip 2 prototype: test notes for Elecrow (2026-12-10)

Notes on the first sample, checked against the 2026-10-28 schematic.

Hi Wilson,

Thank you for the sample. It is in good shape: almost everything works. We
found one new power problem on battery, and there are a few changes we would
like in rev 2. We are still testing the low battery problem you reported on
Nov 18, and will write to you about it separately.

## 1. What works

Screen, touch (5 fingers), line in and out, S/PDIF in and out, MIDI in and out,
CV in and out (both channels), gate in and out, Wi-Fi, Bluetooth, microSD, both
USB host ports, USB to a computer, the I2C jacks, battery charging, and running
from a full battery.

CV out is accurate on this board: CV OUT 1 is within about 0.1 V from -10 V to
+10 V, and the two channels agree within 0.05 V from -5 V to +5 V. We do not see
the CV1/CV2 difference you measured in November. Did you find the cause?

Line out is correct in stereo. With all four J20 switches OFF and a full-scale
sine, each channel gives 5.9 Vpp (2.0 V RMS) on an oscilloscope, and left and
right match within 0.01 V. Left is on the tip and right on the ring, with no
crosstalk we can measure (a different tone on each side shows up only on its
own side). In silence we see no hum from the power supply or other parts of the
board.

## 2. Please change in rev 2

### 2.1 Power dips when USB is unplugged with a battery connected (important)

**What happens:** with a nearly full battery (4.11 V) and USB connected, the
sound is normal. When we unplug USB, the board keeps running, but the sound
becomes very loud and distorted until we restart the board.

**Why:** the PCM9211 (audio codec) resets itself at that moment. We read its
registers: our settings were gone and the power-on defaults were back. The
ESP32-P4 does not reset. We think the codec's +3V3 rail (U22, MT2492) dips
for a moment while power changes from USB to battery through Q3.

We have added a software repair: it detects the reset and reloads the settings.
But the dip should be fixed in hardware.

**At a half-full battery it is worse: the codec loses power completely.** We
repeated this with the battery at 3.87 V (50%), playing a 1 kHz tone from LINE
OUT into LINE IN and looping CV OUT 1 into CV IN 1. The moment we unplugged
USB:

- the PCM9211 stopped answering on I2C (address 0x40), and stayed off
- all audio stopped, line out as well as line in (the ESP32-P4 takes its audio
  clocks from the PCM9211)
- the STC8 read 3.70 to 3.72 V under load
- CV OUT 1 stayed accurate at +4 V and -4 V, so the +/-12 V rails were still
  working at that voltage

It stayed like this for the 22 seconds we ran on battery. When we plugged USB
back in, the PCM9211 came back with its power-on defaults. This is the MT2492
(U22) problem you found on Nov 18, and it starts at about 3.7 V under load, so
in practice any time the battery is below about half. Removing U22 and feeding
+3V3 from VDD_3V3, as we asked on Nov 18, should fix both this and the dip
above.

We also heard the coil whine you reported. It pulses on and off in time with
the blinking red LED (see 2.9, item 3).

**A full discharge on battery, no unplugging (Dec 14).** To separate the low
voltage from the unplug transient, we charged the battery to 4.15 V, unplugged
USB, and let it run on battery with the same 1 kHz LINE OUT -> LINE IN and
CV OUT 1 -> CV IN 1 loopbacks, logging once a second:

| time on battery | battery (STC8) | what happened |
|---|---|---|
| 0 | 4.14 V -> 3.99 V | unplugged: the PCM9211 reset once and our software repair recovered it (the dip above) |
| 0 to 104 min | 3.99 V -> 3.66 V | everything passed: audio, CV, I2C |
| about 104 min | about 3.66 V | **coil whine started**, pulsing with the red LED |
| 104 min | **3.64 V** | **the PCM9211 dropped off I2C and all audio stopped**; CV OUT/IN still accurate |
| +100 s | 3.65 V | USB plugged back in: the whine stopped at once |
| +100 s to +4.5 min | 3.65 V -> 3.81 V (charging) | **the PCM9211 kept resetting, about twice a second (307 resets)** |
| +4.5 min | **3.81 V** | resets stopped; everything passed again |

What this adds to the above:

1. **The codec drops out at about 3.64 V on a slow discharge too**, with no
   transient. CV and the +/-12 V rails are fine at that voltage, so it is only
   the codec's +3V3 supply.
2. **The whine starts at the same voltage the codec fails.** The red LED had
   been blinking since the unplug at 4 V and there was no whine until 3.66 V.
   So the LED is not the cause, but its pulsed current modulates it. Our guess
   is U22 (MT2492) losing regulation as the battery approaches +3V3 plus its
   dropout.
3. **Plugging USB back in does not fix it until the battery has charged to
   about 3.81 V.** While charging from a low battery the codec reset
   continuously for over 2 minutes. This suggests U22's input follows the
   battery voltage even when USB is connected. In practice: a customer who
   plugs in a Tulip with a flat battery gets broken audio for the first few
   minutes.

All three point at U22 and support the Nov 18 change (remove U22, feed +3V3
from VDD_3V3). Please check that VDD_3V3 stays in regulation down to about
3.4 V on the battery, and while charging from a low battery with USB
connected.

For runtime: the board ran 104 minutes from 3.99 V to 3.64 V with the screen
on, audio playing and CV toggling. The battery is two unlabeled 18650 cells in
parallel, so we cannot turn that into a current. A measured battery current
from your side would help with our case and battery choices.

**Please:**

1. Look at VDD5V, +3V3 and VDD_3V3 on an oscilloscope while you unplug USB with
   a battery connected, and send us the captures.
2. Make sure the switch from USB to battery does not drop any rail. The changes
   we asked for on Nov 18 (remove U22, feed +3V3 from VDD_3V3) may fix this, but
   only if VDD_3V3 itself does not dip.

### 2.2 Battery connector J3: reverse the polarity

J3 is wired opposite to every JST-PH battery we own, including Adafruit's. A
customer who plugs in one of those could damage the board. Please **swap + and
-** on J3 to match Adafruit's single-cell LiPo batteries, and print large
**+** and **-** marks next to the connector.

### 2.3 microSD: add series resistors

With Wi-Fi on, fast writes to the card caused errors and restarted the board. It
works reliably when we lower the ESP32-P4's pin drive strength, so this looks
like signal quality. Please add **22-33 ohm series resistors** near the P4 on
CLK, CMD and D0-D3, and check the decoupling capacitors at the card's VDD.

### 2.4 From our October reply, not yet on the 10-28 schematic

| item | 10-28 schematic | please change to |
|---|---|---|
| Charge current, R16 | 1.7 k | a value for about 1 A, if heat allows |
| U13 unused inputs, pins 4-7 | not connected | GND |
| "GATE_IN" text at the ADS1015 (U20, AIN3) | still there | delete the text |

### 2.5 J20 (the 10 Vpp switch): lever numbers are reversed

On this board, levers **1 and 2** change the **line out** level and levers 3
and 4 change line in. The schematic, and our AMYboard, have it the other way
round: 1 and 2 for line in, 3 and 4 for line out. With levers 1 and 2 ON the
line out was 19.8 Vpp; with all four OFF it is 5.9 Vpp. We think the switch
was placed rotated 180 degrees (or its footprint pins are reversed). Please
check, and make lever 1 and 2 the line in switches as on the schematic, so the
same instructions work for AMYboard and Tulip 2.

### 2.6 CV IN 1 and CV IN 2: read 0 V when nothing is plugged in

The CV inputs are biased to the middle of the ADC range (39.7 k from the jack
into the 16.2 k / 25.5 k divider to A3V3), so with nothing plugged in the ADC
reads a voltage that is not there. Our AMYboard users are already asking about
this. We want an unplugged CV input to read 0 V.

The CV jacks (J22 and the CV IN 1 jack) are switched jacks, and their switch
pins are not connected now. **Please connect the tip's switch contact to
GND**, so that the tip is shorted to ground when nothing is plugged in, and
disconnected from ground when a plug is inserted. Please check on the jack's
datasheet which pin is the tip switch, and that it is closed when no plug is
inserted.

Optional, if there is room: a voltage follower (one half of a TL072, on the
existing +/-12 V rails) between each CV IN jack and its 39.7 k resistor, with
a 100 k resistor from the jack tip to GND. This gives the input a high input
impedance, so sources with a high output impedance also read correctly. The
switch change alone is enough to fix the 0 V problem.

### 2.7 Power switch SW1: make it reachable through a case

The power switch is a small slide switch on the back of the board, and its
lever points straight up from the back. The lever's top is 6 mm above the
board, but other parts on the back are 11 mm tall, so the back wall of a case
is about 13 mm above the board. The lever ends about 7 mm below the outside of
the case, and a finger cannot reach it. Our printed case needs a deep pocket
cut into its corner just for this switch.

**Please change SW1 to one of these**, in order of preference:

1. A **right-angle (side-actuated) slide switch** at the board edge, with its
   lever pointing out past the edge by 2 mm or more, like the jacks and the
   USB-C connector. The case then needs only a small slot in its side wall.
2. If it must stay on the back: a slide switch with a **tall lever**, with the
   lever's top 12 mm or more above the board.

Please keep it a slide switch, in the same electrical position in the circuit,
and tell us the part number so we can put it in the case model.

### 2.8 I2C jacks: the plug should go in from the top edge, not from the back

The two I2C jacks on the top edge are vertical connectors: the cable plugs in
straight down onto the back of the board. Inside a case, the plug and its
cable would have to come out through the back wall, and the cable sticks
straight out behind the unit.

**Please use the right-angle (side-entry) version of the same connector**,
with its opening flush with the top edge of the board and facing up, like the
audio jacks on the side edge. The cable then plugs in from the top of the
case through a small slot. Please keep the same pin order and the same
positions along the edge.

### 2.9 STC8 battery firmware: three problems

Thank you for the STC8 register map (2026-12-14). We now read the battery at
0x2F and show it on the screen. We found three problems in the STC8 firmware:

1. **More than half of all reads return zeros.** When we read 11 bytes from
   register 0x00, bytes 4 to 10 (battery voltage, percent, charge state, LED
   mode) are all 0 in about 23 of 40 reads, while bytes 0 to 3 (the ADC
   voltage) are correct. The STC8 seems to clear and refill its buffer while we
   read it. Please make the update atomic: fill a second buffer and copy it in
   one step, or do not change the buffer while an I2C read is in progress.
   Your notes also say the I2C send code increments the address twice; please
   fix that too. We retry in software for now.
2. **With no battery connected, it reports a full battery.** With USB connected
   and nothing on J3, it reads 4.53 V, 100%, state 2 ("full"), and the green LED
   is on. A user would think a battery is there and charged. Please detect "no
   battery" (for example, voltage above 4.35 V, which no single LiPo cell
   reaches) and report it as its own state, with the LEDs off. We do this check
   in software for now.

3. **On battery, it reports a charge fault.** As soon as USB is unplugged, the
   charge state changes from 1 ("charging") to 4 ("abnormal"), and the red LED
   starts blinking. The battery was 3.87 V, so this is not the low-battery
   blink. Your reference code reads CHARGE and DONE both low as abnormal; with
   no USB power, the charger's status pins seem to read low instead of high.
   This is the once-per-second blinking we asked about. Please report "not
   charging" (state 3, LEDs off) when USB is not connected, for example by
   pulling CHARGE and DONE up to the battery side or by sensing VBUS.

With a battery connected and charging, the readings look right (3.85 V, 50%,
charging, red LED).

## 3. Please send us

1. **The rev 2 schematic**, with the power changes from Nov 18. The 10-28 one is
   older than that request.
2. **The screen's exact module part number.** Thank you for the EK79007 code and
   the datasheet (M090HKI30-A01 / WD090SKM30AC-T2). We now use your sync widths
   (HSYNC 70, VSYNC 10) at 55 MHz, which gives 60 Hz, and the picture is good.
   Please confirm which of the two modules is fitted, and send its timing
   limits: the timing table in the datasheet is an image we cannot read.
3. **The STC8 firmware version** on the boards, so we know our register map
   matches it.
4. **The charge light.** Thank you for explaining it. We read the registers
   while it blinked: it was the charge-fault state, not low battery (see 2.9,
   item 3).
5. **The answers from our Nov 18 email:** the RY3420's spare current, its output
   at 3.4 V battery, the current used by the 13.5 V and -12.6 V rails, and the
   low battery cut-off voltage you choose.
6. **The ESP32-C6 firmware version** you flash. It is newer than on our other
   boards and behaves differently, so please keep one fixed version for
   production.

## 4. Not tested yet

- the +/-12 V rails at full CV output (+/-10 V) on battery, and below 3.7 V
- the power switch on battery
- 5V_EXT (U27), the case connector (U26), and USB ports 3 and 4 on H2
- line in level with the J20 input switches ON
- running for many hours

Thank you!

Brian
