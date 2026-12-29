# Tulip 2 handheld case: brief for a mechanical designer

Tulip 2 is a small music computer: a 9 inch touch screen with one circuit board behind it. We want
an optional case that turns it into a handheld, with an analog stick under the left thumb, four
keys under the right thumb, a battery inside and a kickstand on the back.

We are programmers, not case designers. We have a working parametric model that fits the board
and passes its own collision check. We want you to turn it into a case that is comfortable to
hold, looks finished, and can be made by a factory.

![front](out_v2/view_front.png)
![back](out_v2/view_back.png)

## What we give you

| File | What it is |
|---|---|
| [`out_v2/tulip2_case_v2_assembly.step`](out_v2/tulip2_case_v2_assembly.step) | The whole design: front shell, back shell, kickstand, and blocks for the board, screen, battery, stick and keys |
| [`out_v2/tulip2_case_v2_front.step`](out_v2/tulip2_case_v2_front.step), [`_back.step`](out_v2/tulip2_case_v2_back.step), [`_stand.step`](out_v2/tulip2_case_v2_stand.step) | The three printed parts, each lying as it would print |
| [`case_v2.py`](case_v2.py) | The FreeCAD script that makes them. Every size is a named number at the top, with where it came from |
| [`../tulip2_case_front.png`](../tulip2_case_front.png), [`_inside.png`](../tulip2_case_inside.png), [`_stack.png`](../tulip2_case_stack.png) | Drawings: front, inside, and the thickness in layers |
| The board maker's STEP file of the board | We send this to you directly. Please do not publish it |
| A real board with its screen | We can post one to you, if you want it |

We printed an earlier, thicker case ([`case.py`](case.py), 24.5 mm) on a filament printer for the
first sample board, and it fits. The screen opening sizes below come from that print. **The new
design here has not been printed.**

## The design now

- Outside: 227.7 x 179.5 x 18.8 mm. The board is 222.7 x 130.5 mm, so the case is 5 mm wider.
- Two shells that part at the back face of the board. The board with its screen drops face down
  into the front shell. Six M3 screws go in from the back: four through the board's corner holes
  and one in each grip.
- Thickness, front to back: front wall 1.5, foam 0.3, screen and board 9.0, parts and battery
  6.2, back wall 1.8.
- Grips hang 46 mm below the board and are 62 mm wide. Corner radii: 24 mm outside, 18 mm inside.
- Battery: one flat cell, up to 138 x 85 x 3.5 mm, held by four ribs on the back shell.
- Kickstand: two legs and a bar, 3 mm thick, folded flat into grooves in the back. It turns on
  two 2 mm pins near the top and holds the screen at up to 68 degrees from the table.
- Stick and keys sit on a second small board (the "grips board") screwed to the front shell.
- Openings: 8 audio jacks and a microSD slot on one side, 4 USB-C ports and the power slider on
  the other, 2 Grove sockets on top, 2 pinholes on the back for BOOT and RESET.

## What must not change

1. **Total thickness 19 mm or less**, and the back flat enough to lie on a table.
2. **The screen opening**: 199.7 x 118.1 mm, placed as in the model, with a 45 degree chamfer on
   its outside edge. The extra 6 mm below the picture is on purpose: without it a finger hits the
   wall and not the bottom row of the screen.
3. **Every port stays reachable**, and a microSD card can be pushed in and pulled out with a
   fingernail.
4. **The battery comes out** when the back shell is off. No glue on the board.
5. **The board comes out** without breaking anything.
6. **No change to the main board.** It is being made now.

## What we want you to do

1. **Shape the grips for hands.** The model has flat faces and a 3 mm round on the back edge. We
   want the back of each grip to be rounder and more comfortable, within the 19 mm.
2. **Make the two shells join properly**: a lip and groove at the parting line, screw bosses with
   ribs, and brass heat-set inserts or good self-tapping bosses. Now the shells just meet flat.
3. **Design the kickstand hinge.** It must have friction, so the stand stays at any angle and
   stays shut when folded. The model has plain pins with no friction. A 4.5 x 3 mm plastic leg
   may bend too easily: a bent steel wire or a stamped steel part may be better. Your choice.
4. **Finish the power slider opening.** The slider's lever comes out of the side of the board by
   only 1.6 mm, so the model thins the wall around it. Make it easy to use with a thumb.
5. **Design the key caps and the stick cap**, and how they are held in. The model has plain
   cylinders. A silicone pad or loose plastic caps with a flange are both fine.
6. **Hold the battery well**: the pocket, a foam pad, an insulating sheet over the board's parts,
   and a path for its wires to the plug on the board's bottom edge.
7. **Add a small window or light pipe** for the charge lights. We will send their positions.
8. **Check wall thickness and fine detail** for the print process below.
9. **Draw one exploded assembly picture and a hardware list** (screws, inserts, pins, foam).

## How it will be made

The factory will 3D print the parts and assemble them. They do not design cases, so your files
are what they make. Please design for **nylon powder printing (MJF or SLS)**: no supports, about
1.5 mm minimum wall, about 0.3 mm clearance between moving parts. If the case sells well we may
injection mould it later, so prefer shapes that could be moulded (even walls, draft possible), but
do not spend time on a full mould design now.

## Things that are not settled

- **Part heights.** Seven parts on the board's maker's model are taller than the 6.2 mm space. The
  maker has agreed to lower four of them. Three more (7.3 mm square, 7.7 mm tall, likely
  capacitors) have been asked about and not answered. `case_v2.py` lists all of them and prints
  them when it runs. If they stay tall, the back needs a local bump or the case grows by 2 mm.
- **Mounting holes.** The four corner holes are where we asked for them to be. Not yet confirmed
  on the final board.
- **The stick, the keys and the battery cell are not chosen.** The model uses blocks: a stick 5 mm
  tall on a 16 mm square, keys with 9.5 mm caps in a 20 mm diamond.
- **The kickstand's left leg is tight.** Its groove is 0.05 mm from the audio jack parts. The
  legs can only go in two strips of the board (23 mm and 171.5 mm from the jack edge), where no
  part is taller than 1.7 mm.
- **The grips board** is placed in KiCad for the older, larger case. We will redraw it to the
  outline you settle on.

## What we want back

- STEP files of each part and of the assembly, and your native CAD file.
- One revision after we print and test your first version.
- The exploded picture and the hardware list.

Questions: open an issue on this repository, or use the address we wrote to you from.
