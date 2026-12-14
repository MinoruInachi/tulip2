# Read Elecrow's STEP and list every part with its bounding box, so case.py's
# numbers come from the model and not from a ruler.
#   /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd measure.py
# Writes out/parts.tsv: label, xmin, xmax, ymin, ymax, zmin, zmax (mm), biggest first.
import os
import FreeCAD, Part

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.environ.get("STEP_SRC", os.path.join(HERE, "elecrow_tulip2_2026-10-12.step"))
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

# One compound, no document: the assembly tree's names are lost, so parts are
# told apart by where they are and how big, which is all a case needs.
shape = Part.Shape()
shape.read(SRC)
rows = []
for s in shape.Solids:
    b = s.BoundBox
    rows.append((b.XLength * b.YLength * b.ZLength, b))
rows.sort(key=lambda r: -r[0])
bb = shape.BoundBox
with open(os.path.join(OUT, os.environ.get("STEP_OUT", "parts.tsv")), "w") as f:
    f.write("ALL\t%.2f\t%.2f\t%.2f\t%.2f\t%.2f\t%.2f\n" % (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
    for vol, b in rows:
        f.write("solid\t%.2f\t%.2f\t%.2f\t%.2f\t%.2f\t%.2f\n" % (
            b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax))
print("solids:", len(rows))
