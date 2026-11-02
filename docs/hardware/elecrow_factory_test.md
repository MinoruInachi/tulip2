# Tulip 2 prototype: hardware test instructions

For Elecrow, for the first prototypes of "ESP32-P4_Display_9.0_inch_TULIP_CC".

The firmware has a test program built in, called **hwtest**. It tests the
screen, touch, audio, gate, CV, MIDI, USB, microSD, Wi-Fi and the I2C chips.
Most tests check themselves with a patch cable from an output jack to the
matching input jack. You do not need audio test equipment. The tests a person
has to judge (colours, sound) have **PASS** and **FAIL** buttons.

At the end, hwtest writes a report file to the microSD card. Please send us
the report file for every board you test, and the notes from section 5.

## 1. What you need

| item | used for |
|---|---|
| 2 × 3.5 mm **stereo (TRS)** patch cables, male to male | audio, MIDI, gate and CV loopbacks |
| 1 × 3.5 mm **mono (TS)** patch cable, male to male | checking that each mono jack uses the tip |
| 1 × female-to-female jumper wire (2.54 mm) | CV out 2 → CV in 2 on header H1 |
| headphones (3.5 mm) | listening test |
| a USB keyboard and a USB mouse, with USB-C adapters if needed | USB host test |
| a computer and a USB-C cable | USB device test, flashing, serial log |
| a microSD card, FAT32 | microSD test and the report file |
| a multimeter | gate and CV voltages |
| a 2.4 GHz Wi-Fi network nearby | Wi-Fi test |
| optional: a MIDI keyboard or synth with a TRS type A adapter | MIDI with a real instrument |
| optional: a LiPo battery | power tests |

## 2. Flash the firmware

We send one file, `tulip2-elecrow-v1.bin`. It contains the bootloader, the
partition table, the firmware and the drum samples. Flash it at address 0x0
through the **UART0** USB-C port (the CH340):

```
esptool.py --chip esp32p4 -p PORT -b 921600 write_flash 0x0 tulip2-elecrow-v1.bin
```

If esptool cannot connect, hold **BOOT**, press and release **RESET**, then
release BOOT, and try again. Press RESET after flashing.

Keep a serial terminal open on the UART0 port at 115200 baud while you test
(optional, but useful). The board prints `Welcome to Tulip 2` there when it
starts, and hwtest prints one line per result, for example `hwtest cv PASS worst error ch1 0.04 V,
ch2 0.06 V`.

## 3. Start hwtest

1. Put the microSD card in.
2. Turn the board on. After the startup animation there is a text prompt and a
   task bar along the bottom.
3. Tap the **tulip button** at the left of the task bar, then **Dev**, then
   **hwtest**. With a USB keyboard you can type `run("hwtest")` at the prompt
   instead.

The tests are listed down the left. Tap a test to open it. The square next to
each test turns **green** for pass and **red** for fail. Grey means not tested
yet, yellow means running. Results are kept when the board is turned off. To
start a new board, use **Clear all** on the Report page.

**About the jacks.** Every jack is a 3.5 mm TRS jack. For a mono signal (CV,
gate) the signal must be on the **tip**. A stereo cable connects tip to tip and
ring to ring, so it works even if a signal is wrongly on the ring. Each mono
test therefore asks you to repeat it with a **mono** cable. A mono plug
connects the ring to ground, so a signal on the ring will fail.

## 4. The tests

### 4.1 Board

Opens by itself. It shows the board name, firmware version, **chip id**,
screen size, Wi-Fi MAC address, flash size and whether the CV chips were found.

**Pass:** board `ELECROW_V1`, screen `1024x600`. Please write the chip id on
the board's label so we can match it to its report file.

### 4.2 Screen

Tap **Show test patterns**. Tap the screen to go to the next pattern:

| pattern | look for |
|---|---|
| red, green, blue, white, black | dead (always dark) or stuck (always lit) pixels, uneven brightness, colour tint |
| ramps (grey, red, green, blue) | smooth from black to full colour, left to right, with no steps, bands or missing colours |
| colour bars | eight clear colours: white, yellow, cyan, green, magenta, red, blue, black |
| grid | a white 1-pixel line on **all four edges**, and straight grid lines. If an edge line is missing or doubled, the resolution or timing is wrong |

Then tap **10%**, **50%** and **100%**. The backlight must dim and brighten
smoothly, with no flicker.

Press **PASS** or **FAIL**. If it fails, please write down what you saw (or
take a photo).

### 4.3 Touchscreen

Tap **Start touch test**. Eight red squares appear: the four corners and the
middle of each edge. Tap each one; it turns green. Then put **five fingers** on
the screen at the same time; a yellow dot follows each finger, and "most"
shows the largest number of fingers seen. Tap **done**.

**Pass:** all eight squares and at least 5 fingers. It grades itself.

If a dot appears in a different place from your finger (mirrored left/right
or up/down), please tell us: the firmware's touch orientation is not yet
confirmed for this panel.

### 4.4 Audio in / out

**Listening:** plug headphones into **LINE OUT**. Tap **Left tone**: a low
tone (440 Hz) only in the left ear. Tap **Right tone**: a higher tone (660 Hz)
only in the right ear. Both must be clean, with no hum, buzz or crackle. Tap
**Stop**.

**Loopback:** connect LINE OUT to LINE IN with a **stereo** cable. Tap **Run
test**. It plays the left tone and checks that it arrives on the left of LINE
IN and not the right, then does the same for the right. It also checks that
LINE IN is quiet when nothing plays.

**Pass:** each tone reaches its own side with a peak above 0.03, the other side
gets less than a quarter of it, and the input noise is under 0.02. The status
line shows the measured values. The **LINE IN** meter on this page shows the
input level live, so you can also play music into LINE IN from a phone to
check it.

Leave the 10 Vpp switch (J20) where it is from the factory and write down its
position. If LINE IN hears nothing, check J20 and the cable first.

### 4.5 Gate in / out

Connect **GATE OUT** to **GATE IN** with a stereo cable and tap **Run test**.
It sets gate out low, then high, and checks that gate in follows. Then it sends
20 short pulses and counts them at gate in.

**Pass:** gate in follows both levels and all 20 pulses arrive.

Then, with a multimeter on GATE OUT (tip to sleeve): **Gate on** gives about
**+5 V** (4.5 to 5 V), **Gate off** gives **0 V**.

Repeat **Run test** with a **mono** cable. It must still pass.

### 4.6 CV in / out

Connect **CV OUT** to **CV IN** with a stereo cable. On the internal header
**H1**, connect **CV OUT 2** to **CV IN 2** with one jumper wire. Tap **Run
test**. It sets each output to -4, -2, 0, +2 and +4 V and reads the matching
input.

**Pass:** every reading is within 0.25 V of the voltage that was set. The
status line shows the worst error on each channel; we expect under 0.1 V.

The live line shows both CV inputs all the time. With a multimeter on CV OUT
(tip to sleeve) and on the H1 CV OUT 2 pin, the buttons **-10 V**, **-5 V**,
**0 V**, **+5 V** and **+10 V** hold both outputs at that voltage. Please write
down the multimeter reading for each button and each output. We expect each
within 0.1 V. Note: CV IN can read from -10 V to about +6.3 V, so a reading
of +6.3 V with +10 V out is correct.

Repeat **Run test** with a **mono** cable on CV OUT → CV IN. It must still
pass.

### 4.7 MIDI in / out

Connect **MIDI OUT** to **MIDI IN** with a **stereo** cable. Tap **Run test**.
It sends a note on, a control change, a program change and a note off, and
checks that all four come back exactly the same.

**Pass:** "4/4 messages came back". You may hear a short note from LINE OUT
during the test; that is normal.

Optional, with real instruments (using a TRS type A to DIN adapter):

- a MIDI keyboard into MIDI IN: every key you play shows in the list on this
  page, and plays a sound on LINE OUT.
- MIDI OUT into a synth: **Send note** plays middle C for a third of a second.

### 4.8 USB keyboard and mouse

Plug a USB keyboard and a USB mouse into the board's **USB host** ports. The
page lists every device it sees. Type a few letters (they appear after
"typed:"), move the mouse (the position changes, and an arrow moves on the
screen), and click the **left** and **right** buttons.

**Pass:** it grades itself when a key and both mouse buttons have been seen.

Please check **every host port**: the two USB-C host ports, and ports 3 and 4
on header H2 if you have a cable for them. Move the keyboard to each port in
turn and check that it appears in the list and types. Write down any port that
does not work. A USB gamepad, if you have one, shows its buttons on the
"gamepad" line.

### 4.9 USB to a computer

Connect the **USB2.0** USB-C port to a computer.

**Pass:** "connected: True speed: high". It grades itself.

On the computer, check that these appear:

- a sound device named **Tulip 2** with 2 inputs and 2 outputs
- MIDI ports named **Tulip 2**
- a serial port (on macOS `/dev/cu.usbmodem...`, on Windows a COM port)

### 4.10 microSD card

Put a FAT32 card in and tap **Run test**. It writes 1 MB, reads it back,
checks it, and deletes it.

**Pass:** the data reads back correctly. The status line shows the card size
and the write and read speeds; please write them down. Also check that the card
goes in and comes out easily from the board edge.

### 4.11 Wi-Fi radio

Tap **Run test**. It takes about one second.

**Pass:** at least one network is found. Please write down the best signal
strength (for example -45 dBm) and roughly how far away the access point is.

### 4.12 I2C chips

Tap **Run test**. It looks for the chips on the board's I2C bus:

| address | chip |
|---|---|
| 0x40 | PCM9211 audio codec |
| 0x48 | ADS1015 (CV in) |
| 0x58 | GP8413 (CV out) |
| 0x5D or 0x14 | GT911 touch controller |

**Pass:** all four are found. Other addresses are listed as "(other)". The
STC8 power chip should appear there; please tell us its address. If almost
every address answers, the bus is not working (for example a missing pull-up
or a short).

### 4.13 Report

Tap **Save report**. It writes `hwtest_<chip id>.txt` to the microSD card and
prints the same text on the serial port. Please collect the files from all
boards and send them to us.

## 5. Checks without hwtest

These parts have no automatic test yet. Please check them by hand and write
down the result.

| part | how to check | pass |
|---|---|---|
| UART0 (CH340) | serial terminal at 115200, press RESET | `Welcome to Tulip 2` appears, and typing `1+1` and Enter answers `2` |
| BOOT and RESET buttons | used while flashing | RESET restarts; BOOT + RESET enters download mode |
| power switch | turn off and on, on USB power and on battery | the board turns fully off and on |
| battery charging | connect a LiPo and USB power | the charge LED lights, and turns off or changes when full. Please measure the charge current if you can |
| battery power | remove USB power | the board keeps running on the battery |
| 5V_EXT input | power the board from a 5 V supply on U27 only | the board runs |
| I2C jacks and case connector (U26) | connect any Qwiic/STEMMA QT device (3.3 V), run the I2C test | its address appears as "(other)" |
| S/PDIF in / out (H1) | needs S/PDIF equipment | optional for now |
| Bluetooth | Settings → Devices → Bluetooth, pair a Bluetooth LE keyboard | it types at the prompt. Optional |

## 6. If something does not work

- **The screen stays black or shows garbage.** The panel's timing settings in
  this firmware are copied from a 7" panel with the same controller (EK79007),
  and may be wrong for this panel. Please send us the serial boot log, a photo
  of the screen, and the panel's part number and datasheet.
- **A test fails.** Run it again once. If it fails again, please note the
  status line text (or take a photo) and check the cable. Swap in a different
  cable before reporting a jack as broken.
- **The board restarts by itself.** Please send the serial log and tell us
  what was happening when it restarted.

Thank you!
