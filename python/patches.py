"""patches — AMY's patch and drum names, under the name sketches ask for.

`import patches` is what an AMYboard World sketch does to turn a number
into something it can put on the OLED (`patches.patches[n]`) and to find
which note plays which drum (`patches.drumkit`). It is tulipcc's module
(tulip/shared/py/patches.py), so the names AND THE INDICES have to be
tulipcc's exactly — a sketch showing "A13 Trumpet" for patch 3 is worse
than one showing nothing.

**`patches` is a VIEW over the generated table, not a second copy of
it.** tulip5 already has these names in `build/gen/voices_patches.py`,
baked by `tools/gen_voices_patches.py` out of amy's own `patches.h`, and
this repo's whole manifest section is about what two hand-kept copies of
one list do to you. The two were compared entry for entry — 256 of them,
**zero differences** once the bank prefix is taken off — so the only
work here is stripping that prefix: `voices` and the amyboard panel want
"Juno A11 Brass Set 1" because they show one bank at a time, and a
sketch indexing a flat 0..256 wants "A11 Brass Set 1".

Two small, deliberate differences from tulipcc's file:

- **Index 256 is `dpwe Piano`**, which is past the end of amy's baked
  DX7 bank and so is not in the generated table. It is written out here,
  which is the one name this module owns.
- **No trailing spaces.** tulipcc's DX7 half is padded to ten columns
  ("BRASS   1 "); the generated table is not. A name is for drawing, and
  the padding was an artefact of the sheet it was typed off.

`drumkit` IS a copy, because nothing generated has it: it is
`(base_midi_note, name, general_midi_note)` per preset of amy's baked
TR-808 bank, and the GM column in particular is a mapping tulipcc made
rather than anything amy states. `build/gen/gamma_sounds.py` has the
same presets under different names and without that column.
"""

# The Gamma9001 TR-808 bank, which is what every tulip5 target bakes as
# amy's ROM set (-DGAMMA9001; see CLAUDE.md on what a build without it
# plays instead). Index is the preset number. From tulipcc's patches.py.
drumkit = [
    (60, "Kick", 36),
    (60, "Kick 2", 35),
    (60, "Kick 3", None),
    (60, "Clap", 39),
    (60, "Clave", 75),
    (60, "Conga Hi", 63),
    (60, "Conga Lo", 64),
    (60, "Conga Mid", 62),
    (60, "Cowbell", 56),
    (60, "Closed Hat", 42),
    (60, "Open Hat", 46),
    (60, "Shaker", 70),
    (45, "Snare", 38),
    (52, "Snare 2", None),
    (41, "Snare 3", 40),
    (90, "Rimshot", 37),
    (61, "Low Tom", 45),
    (67, "High Tom", 48),
    (59, "Cymbal", 49),
]

# What the generated names are prefixed WITH, longest first so a bank
# whose name is a prefix of another still comes off cleanly.
_BANKS = ("Juno ", "DX7 ")
# ...and the one patch past the end of the baked banks.
_EXTRA = ("dpwe Piano",)


def _flat():
    """The generated table with its bank prefix off, plus the extras.

    A build with no generated table answers [] rather than a list whose
    indices are wrong — a lookup that returns nothing is a name a sketch
    can leave blank, and one that returns the wrong patch is a lie."""
    try:
        from voices_patches import PATCHES
    except ImportError:
        return []
    out = []
    for nm in PATCHES:
        for bank in _BANKS:
            if nm.startswith(bank):
                nm = nm[len(bank):]
                break
        out.append(nm)
    out.extend(_EXTRA)
    return out


patches = _flat()


def name(number, default=""):
    """`patches.name(n)` — the same lookup, without the IndexError.

    Not tulipcc's (it has the list and nothing else), and added because
    the list is the thing every caller then has to bounds-check: a patch
    number arrives from a knob, a CC or a sketch's own arithmetic, and
    none of those is guaranteed to be inside 0..256."""
    try:
        n = int(number)
    except (TypeError, ValueError):
        return default
    if 0 <= n < len(patches):
        return patches[n]
    return default


def drum(preset, default=""):
    """The name of a drum preset, or `default`."""
    try:
        n = int(preset)
    except (TypeError, ValueError):
        return default
    if 0 <= n < len(drumkit):
        return drumkit[n][1]
    return default
