# isostage — Kenney Platformer Kit models for the isostage demo

Twelve low-poly .glb models by Kenney (kenney.nl), CC0, from the
Platformer Kit — taken from the shorepine/kenney library repo already
STRIPPED to what surfer.mesh() reads with their textures embedded
(tools/glbtools.py), so each file here is self-contained and identical
to what the asset service serves for the same path
(`3d/platformer/<name>.glb`).

`tools/gen_isostage.py` bakes them into `build/gen/isostage_models.py`
for the frozen targets. What ships is still real .glb: the app loads
each one through `surfer.mesh()`, the same call a user's own model
goes through.

Creative Commons Zero — support Kenney at https://kenney.nl/donate.
