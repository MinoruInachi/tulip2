# Tulip 2 handheld case (first draft, 2026-12-11)

A front shell (bezel, side walls, grip faces) and a back shell (tub over the components and
battery) around the Elecrow board, with an analog stick in the left grip and four keys in the
right, read by a small case PCB on the board's case connector (U26). The concept is in
[`../case_concept.md`](../case_concept.md).

**There are two designs here.** `case.py` is the first: 24.5 mm thick, for the first sample board,
printed and fitted. `case_v2.py` is the second: 18.8 mm thick, for the V0.2 board, with round
grips, a battery pocket and a thinner kickstand. It passes its collision check and has **not been
printed**. [`designer_brief.md`](designer_brief.md) hands it to a mechanical designer.

```
freecadcmd case_v2.py                  # the second design -> out_v2/, and its collision check
CASE_OUT=out_v2 freecadcmd render.py   # its pictures -> out_v2/view_*.png
```

Everything below is about the first design.

```
freecadcmd measure.py   # list every part in Elecrow's STEP with its bounding box -> out/parts.tsv
freecadcmd case.py      # build both shells into out/, and check nothing collides
freecadcmd render.py    # preview pictures into out/view_*.png
```
`freecadcmd` is `/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd`. Every size is a
parameter at the top of `case.py`. Outside: 228.9 x 191.6 x 24.5 mm, which fits a 256 mm bed.

`elecrow_tulip2_2026-10-12.step` (69 MB, not committed) is Elecrow's model of the board. The LCD's position comes from the earlier 2026-10-09 assembly, which is the only one
with the LCD in it.

## Measured on the sample (2026-12-11)

The last STEP is older than the sample: its top and bottom edges match, but the parts along the
two side edges moved afterwards. These were measured with calipers ([`measure_guide.png`](measure_guide.png)
shows each one). Y is from the board's bottom edge, with the Tulip 2 logo upright.

| What | Parameter | Value |
|---|---|---|
| Jack centres, lowest and highest | `JACK_Y` | 21.5 and 99.0 (pitch 11.07) |
| microSD socket centre | `SD_Y` | 115.0 |
| USB-C centres, lowest and highest | `USB_Y` | 31.5 and 94.0 (pitch 20.83) |
| Power slider centre; top of its lever above the board's back (it points straight up) | `SW_Y`, `SW_TOP` | 112.0; 6.0 |
| BOOT and RESET, from the jack edge; from the top edge | `BTN_XY` | 172 and 184; 5.0 |
| Bottom-edge holes | `BOTTOM_HOLES` | 4.0 mm (pins are 3.7) |
| Power slider body, under the lever | `SW_BODY` | 3.5 |
| Glass edge to the lit area: left, right, top, bottom | `LIT_M` | 6, 6, 6, 9 (opening is 199.7 x 112.5) |
| Glass front to the board's back face | `LCD_GAP` takes the difference | 9.0 (the STEP says 9.6) |

Still to check: the picture's own width and height (too big for the calipers; a ruler will do,
expect 198.7 x 111.5), and which way the power slider slides (assumed along the board's edge).

## Still placeholders

- **Battery:** 95 x 62 x 8 mm, in the middle of the back. Pick a cell and set `BATT`.
- **Case PCB:** placed and netted in KiCad, not routed, and its firmware is not written. See
  [`case_pcb.md`](case_pcb.md).
- **Kickstand:** a U-shaped frame let into the back, flush when folded. Two 160 mm legs run down
  the grip columns (nothing tall sits behind the board there) and a bar across the chin joins
  them; a scallop over the bar is the finger pull. It turns on two M3 x 25 screws with nyloc
  nuts, put in from inside the back shell before the case is closed; how tight the nuts are sets
  how stiffly it holds. It leans the screen from 15 degrees back to nearly flat. Prints as plate 3.
  Not tried in plastic: whether friction alone holds it, and the 4 mm under the hinges against
  whatever is on the board there (X 20-36 and X 187-203, Y 102-115).
- **No battery rails, no rounding on the back edges, and the grips are as deep as
  the body** (25 mm). All in the concept; none in this draft.
- **Screws:** six countersunk M3 from the back, x20 at the corners (through the board) and x19
  in the grips, self-tapping into 2.5 mm pilots. The case PCB takes four M2.5.
