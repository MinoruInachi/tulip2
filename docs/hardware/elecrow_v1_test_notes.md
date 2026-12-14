# Tulip 2 prototype: test notes for Elecrow (2026-12-14)

Notes on the first sample, checked against the 2026-10-28 schematic.

## 1. Please change in rev 2

### 1.1 Power dips when USB is unplugged with a battery connected (important)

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
the blinking red LED (see 1.8, item 3).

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


Make sure the switch from USB to battery does not drop any rail. The changes
we asked for on Nov 18 (remove U22, feed +3V3 from VDD_3V3) may fix this, but
only if VDD_3V3 itself does not dip.

### 1.2 microSD: add series resistors

With Wi-Fi on, fast writes to the card caused errors and restarted the board. It
works reliably when we lower the ESP32-P4's pin drive strength, so this looks
like signal quality. Please add **22-33 ohm series resistors** near the P4 on
CLK, CMD and D0-D3, and check the decoupling capacitors at the card's VDD.

### 1.3 From our October reply, not yet on the 10-28 schematic

| item | 10-28 schematic | please change to |
|---|---|---|
| Charge current, R16 | 1.7 k | a value for about 1 A, if heat allows |
| U13 unused inputs, pins 4-7 | not connected | GND |
| "GATE_IN" text at the ADS1015 (U20, AIN3) | still there | delete the text |

### 1.4 J20 (the 10 Vpp switch): lever numbers are reversed

On this board, levers **1 and 2** change the **line out** level and levers 3
and 4 change line in. The schematic, and our AMYboard, have it the other way
round: 1 and 2 for line in, 3 and 4 for line out. With levers 1 and 2 ON the
line out was 19.8 Vpp; with all four OFF it is 5.9 Vpp. We think the switch
was placed rotated 180 degrees (or its footprint pins are reversed). Please
check, and make lever 1 and 2 the line in switches as on the schematic, so the
same instructions work for AMYboard and Tulip 2.

### 1.5 CV IN 1 and CV IN 2: read 0 V when nothing is plugged in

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

### 1.6 Power switch SW1: make it reachable through a case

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

### 1.7 I2C jacks: the plug should go in from the top edge, not from the back

The two I2C jacks on the top edge are vertical connectors: the cable plugs in
straight down onto the back of the board. Inside a case, the plug and its
cable would have to come out through the back wall, and the cable sticks
straight out behind the unit.

**Please use the right-angle (side-entry) version of the same connector**,
with its opening flush with the top edge of the board and facing up, like the
audio jacks on the side edge. The cable then plugs in from the top of the
case through a small slot. Please keep the same pin order and the same
positions along the edge.

### 1.8 STC8 battery firmware: three problems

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

### 1.9 Corner holes: move them onto the Eurorack grid

We want people to be able to mount the board in a Eurorack case with four
standoffs and no adapter plate. The four corner holes are very close to the
Eurorack rail pattern already, but not on it. Positions are hole centres in mm
from the board's bottom-left corner (the board is 222.67 x 130.47).

| | now | Eurorack | change |
|---|---|---|---|
| Between the top and bottom rows | 124.50 | 122.50 | 2.00 closer |
| Between the left and right columns | 216.70 | 218.44 (43 HP x 5.08) | 1.74 further apart |

**Please move the two rows 1.00 mm toward each other**: the bottom holes from
Y = 2.99 to **Y = 3.99**, and the top holes from Y = 127.49 to **Y = 126.49**.
Keep them 3.2 mm. This is the change that matters: with it the board fits any
rail that uses sliding nuts.

**If you can, also move each hole 0.87 mm toward its side edge**: X = 2.99 to
**X = 2.12**, and X = 219.69 to **X = 220.55**. That puts the columns 218.44 mm
apart, which also fits rails with fixed threaded holes. It leaves only about
0.5 mm of board between the hole and the edge. If that is too little for you
to manufacture, please keep the X positions as they are and tell us.

Please keep the area around all four holes clear of parts on the back for a
6 mm standoff, as it is now.

### 1.10 Tall parts on the back (lower priority)

A case has to be as deep as the tallest part on the back of the board. Today
those are:

| part | height above the board's back |
|---|---|
| H1 and H2 (2x4 pin headers, 2.54 mm; removed by 1.11) | 9.3 mm |
| the two I2C jacks | 8.3 mm |
| BOOT and RESET buttons | 7.6 mm |
| 5V_EXT connector | 6.2 mm |

If it does not cost much, please keep everything on the back **at or under
6 mm**: a low-profile version of the combined header in 1.11, the right-angle
I2C jacks from 1.7, and shorter buttons. With a thinner battery this makes the
case about 2 mm thinner. This is not urgent; the changes above matter more.

### 1.11 Combine H1 and H2 into the 24-pin GPIO header

H1 (S/PDIF in and out, CV IN 2, CV OUT 2) and H2 (USB hub ports 3 and 4) are
two more headers on the back, and the tallest parts there. Please remove both
and put their signals on the 24-pin GPIO header, making it 2x19 (38 pins).
Then the case needs one cutout instead of three.

**Keep pins 1 to 24 exactly as they are now.** Add pins 25 to 38:

| pin | signal | pin | signal |
|---|---|---|---|
| 1 | VDD_3V3 | 2 | VDD5V |
| 3 | VDD_3V3 | 4 | VDD5V |
| 5 | VDD_3V3 | 6 | VDD5V |
| 7 | GND | 8 | GND |
| 9 | GND | 10 | GND |
| 11 | GPIO2 | 12 | GPIO54 |
| 13 | GPIO3 | 14 | GPIO53 |
| 15 | GPIO4 | 16 | GPIO50 |
| 17 | GPIO5 | 18 | GPIO49 |
| 19 | GPIO32 | 20 | GPIO34 |
| 21 | GND | 22 | GPIO33 |
| 23 | GND | 24 | GND |
| **25** | **GND** | **26** | **S/PDIF OUT** |
| **27** | **S/PDIF IN** | **28** | **GND** |
| **29** | **USB3 VBUS** | **30** | **USB4 VBUS** |
| **31** | **USB3 D-** | **32** | **USB4 D-** |
| **33** | **USB3 D+** | **34** | **USB4 D+** |
| **35** | **GND** | **36** | **GND** |
| **37** | **CV IN 2** | **38** | **CV OUT 2** |

Notes:

1. **CV IN 2 and CV OUT 2 are last, with a full row of GND (35, 36) between
   them and everything else.** They carry up to +/-10 V and CV OUT 2 is driven
   from the +/-12 V rails, so it must never be one pin away from a 3.3 V GPIO:
   a slipped jumper would destroy the ESP32-P4. Please keep the same series
   resistors and protection they have on H1 today.
2. **USB3/USB4 VBUS** should come from the same current-limited VBUS as the
   USB-C ports (after the CH217A), not straight from VDD5V.
3. **Route each D-/D+ pair as a 90 ohm differential pair** from the CH334F to
   the header, as for the USB-C ports. In this pinout each pair sits on
   adjacent pins in the same column (31/33 and 32/34).
4. **Height:** please use a low-profile 2.54 mm header (6 mm or less above the
   board, see 1.10). If a 2x19 does not fit where the 2x12 is now, tell us and
   we will move it.

