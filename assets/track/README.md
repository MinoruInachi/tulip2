# track — Kenney Racing Kit + Car Kit models for the track demo

Fourteen low-poly .glb models by Kenney (kenney.nl), CC0 — the circuit
pieces, grandstands and trackside dressing from the Racing Kit
(`3d/racing/<name>.glb`) and the four vehicles from the Car Kit
(`3d/car/{race,truck,suv,van}.glb`, atlas ids D23JE, WWC7U, 67DAK,
28JYE) — taken from the shorepine/kenney library repo already STRIPPED
to what surfer.mesh() reads with their textures embedded
(tools/glbtools.py), so each file here is self-contained and identical
to what the asset service serves for the same path.

`tools/gen_track.py` bakes them into `build/gen/track_models.py` for
the frozen targets — and it does more than bake bytes: the circuit is
assembled there into ONE .glb of glTF nodes placed on the kit's own
1-unit lattice, so the app renders the whole stadium in a single
seamless perspective. The vehicles pass through as real .glb the app
loads through `surfer.mesh()`, the same call a user's own model goes
through.

Creative Commons Zero — support Kenney at https://kenney.nl/donate.
