# lowpoly — Kenney glTF models for the lowpoly demo app

Three low-poly .glb models by Kenney (kenney.nl), taken from the Godot
starter kits on GitHub, MIT licensed:

- `coin.glb`, `character.glb` and `colormap.png` —
  https://github.com/KenneyNL/Starter-Kit-3D-Platformer (models/)
- `building-small-a.glb` —
  https://github.com/KenneyNL/Starter-Kit-City-Builder (models/)

The models reference an external `Textures/colormap.png` (UnityGLTF
export); both kits ship the IDENTICAL 512x512 palette texture, so one
copy serves all three — verified by hash, which is why there is one
file here and not two.

`tools/gen_lowpoly.py` bakes these into `build/gen/lowpoly_models.py`
for the frozen targets, stripping the accessors the renderer never
reads (NORMAL, TANGENT — face normals are computed from the triangles
at load) so the frozen bytes are about half the size of the originals.
What ships is still a real .glb: the app loads it through
`surfer.mesh()`, the same call a user's own model goes through.

MIT License, Copyright (c) 2023 Kenney — see either repo's LICENSE.md.
