# assets/tweens — the tweens demo's four animals

Kenney's Animal Pack, the round style (CC0 — kenney.nl, "Creative
Commons Zero: you can use it for anything, credit is appreciated but
not required"). These four came through the machine's own asset
service, which is why they are not byte-identical to the copies in
surfer's `assets/kenney/lib`: atlas trims a sprite to its ink and
re-encodes on the way out, and these are the exact bytes the demo was
written and eyeballed against.

`tools/gen_tweens_assets.py` bakes them into `build/gen/tweens_assets.py`
for `apps/tweens.py` — the byte-literal module shape every shipped app's
art uses, because a frozen target has no files to sit beside a main.py.
