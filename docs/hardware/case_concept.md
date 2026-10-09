# Tulip 2 handheld case — concept (2026-10-09)

The next step after the Elecrow prototype is a molded case (Elecrow
does this too) that the board drops into.

## What it is

- **Body.** About 245 x 145 mm, around the 9" screen.
- **Grips.** Two grips hang about 55–60 mm below the body. The left grip
  has an analog stick. The right grip has four buttons (a d-pad or
  ABXY).
- **Ports.** Seen from the front: USB-C x4 and the power slider on the
  left edge, the six 3.5 mm jacks on the right edge, and the two I2C
  jacks on the top edge. The case has simple cut-outs for all of them.
  BOOT and RESET are reached through pinholes in the back shell.
- **Stand.** A full-width plastic kickstand, like the Switch 2's, on a
  friction hinge near the top of the back shell. It folds flat into a
  recess and props the case up on a table at any angle. It changes
  only the back shell, with no board impact. The battery bay sits
  below the hinge line.
- **Battery.** A protected 1S LiPo pouch, about 8 mm thick and
  4000–5000 mAh, sits in the back shell over the board. It plugs into
  the board's 2-pin JST-PH.
- **Case PCB.** A strip along the bottom edge that runs into both grips.
  It's the nulllab mini-joystick module laid out flat: CH32V003 at
  I2C 0x5A, the stick, and four keys. Because it keeps the same
  register map, `drivers/minijoy.c` reads it with no firmware change. It
  plugs into the board with a short JST-SH cable carrying I2C, 3V3, GND
  and an interrupt line.
- **Assembly.** Put the board face-down into the front shell (the
  bezel) and screw it in at the four corners plus two bottom-edge
  holes. Screw the case PCB into bosses in the grips. Plug in the two
  JSTs. Close the back shell with screws.

## Dimensions from Elecrow's STEP (rev 1)

| | |
|---|---|
| PCB | 222.7 x 130.4 x 1.6 mm |
| LCD module | 210.6 x 126.5 x 5.0 mm, plus 1.5 mm touch glass |
| Tallest back-side parts | 8.5 mm (2.54 mm headers); jacks ~6 mm |
| Board stack (glass to tallest part) | ~17 mm, so ~25 mm body with the battery |

## Board changes this needs

Requested in [`elecrow_rev2_requests.md`](elecrow_rev2_requests.md) §4:
- a 6-pin case connector on the bottom edge (I2C, 3V3, GND, INT on
  GPIO52, AUX on GPIO51)
- the microSD slot opening on a side edge instead of under the right
  grip
- a battery connector with marked polarity, and a faster charger if
  possible
- the battery gauge's I2C register map
- two more mounting holes
- an external 5 V input (for the Eurorack mount below)
- the STEP file for rev 2

## Firmware this will need

- `minijoy.c` running on the board's single I2C bus (45/46), and
  optionally armed from CASE_INT instead of polling.
- Battery percent in the task bar tray, from the STC8.

## Eurorack: a slim front-mount plate

**The board can't go behind a 3U panel.** A 3U panel is 128.5 mm tall,
and the gap between the rails behind it is only about 108–112 mm. The
board is 130.4 mm tall and the LCD module is 126.5 mm, so neither fits
between the rails. Width is fine: 222.7 mm is 44 HP.

So the plate mounts it **in front of** the rails:

- **Plate.** A 48 HP x 3U plate, 243.6 x 128.5 mm, in aluminium or FR4.
  The Doepfer screw slots sit 7.5 mm in from each side and 3 mm from the
  top and bottom edges. 48 HP leaves a ~10 mm ear on each side that the
  board doesn't cover, so the rail screws (M3, or M2.5 rails) stay
  reachable.
- **Board.** Screwed to the plate's front on ~10 mm standoffs, which
  clear its 8.5 mm back-side parts, with the screen facing out. It
  overhangs the plate by ~1 mm top and bottom. That's fine against
  neighbouring rows, because it sits in front of their panel plane. It
  stands ~20 mm proud of the rails overall.
- **Jacks.** The six 3.5 mm jacks face sideways over the right ear. To
  patch from the front instead, a small jack board could break out the
  2x4 internal header (CV in/out 2, S/PDIF) and copy the main jacks.
  That's a later option.
- **Power.** A small adapter board behind the plate: a standard 10/16-pin
  Eurorack header, then a +12 V to 5 V buck (~0.5 A is plenty), through a
  slot in the plate into the board's 5V_EXT input
  (`elecrow_rev2_requests.md` §4.6). The board already makes its own
  ±12 V for CV from 5 V, so it needs nothing else from the bus.
- **Depth behind the rails.** Only the adapter, ~25 mm, so it fits any
  case including skiffs.

### Does it clear the row above and below? (checked 2026-10-09)

Yes, with room to spare. Stacked rows sit on a 3U pitch of **133.35 mm**,
and a panel is **128.5 mm**, so adjacent rows' panels have a **4.85 mm**
gap between them, about 2.4 mm at each edge. The board is 130.4 mm, so
it overhangs its own plate by **0.95 mm** top and bottom. That leaves
**~3.9 mm** to the edge of the next row's panel. It also sits ~20 mm in
front of that panel's plane, so nothing on the board can touch the
neighbouring module.

The Tiptop Mantis has 2 x 104 HP rows on Tiptop Z-Rails, which leave
**112.5 mm** clear between rail pairs behind the panels. Only the power
adapter goes back there; the upper row allows ~50 mm of module depth.
Its screws are M3. A 48 HP plate leaves 56 HP free in its row.

What to check on a real case:

- **Patch cables from the module above.** Cables in the bottom row of
  jacks on the module directly above will hang down across the screen.
  This is a usability problem, not a collision. The top row of a
  two-row case avoids it, though the module below then patches up past
  the board's bottom edge.
- **The case frame.** If the case's top or bottom trim sits in front of
  the panel plane at the very edge row, the 0.95 mm overhang could touch
  it. Measure before mounting in the outermost position.
