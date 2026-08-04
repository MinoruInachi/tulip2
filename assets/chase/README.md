# Chase — the nes app's built-in fallback cart

`Chase.nes` is Shiru's homebrew NES game **Chase** (2012), written as the
example for his article "Programming NES games in C". It is here so the
`nes` app has a cart to boot on a machine whose user directory holds no
`.nes` at all — the commonest first-run state on every target, and the
only ROM this repo may carry: commercial carts are somebody's copyrighted
game and are never frozen and never committed.

## Provenance and licence

- Fetched from the author's own distribution,
  <http://shiru.untergrund.net/files/nes/chase.zip> (mirrored at the
  [Internet Archive](https://archive.org/details/chase_nes_example_code)).
- The source's own header (`src/game.c`, line 2) reads: "Feel free to do
  anything you want with this code, consider it Public Domain".
- `readme.txt` beside this file is the author's original note, kept
  verbatim for provenance.

## The shape of the cart

24,592 bytes: a 16-byte iNES header, 16 KB PRG, 8 KB CHR — NROM
(mapper 0), NTSC. Small enough that freezing it costs less than one app
icon atlas, simple enough that every emulator core supports its mapper.

`tools/gen_nes_fallback.py` bakes it into `build/gen/nes_fallback.py`,
which the shared manifest freezes for device and web; the desktop reads
`build/gen` off `sys.path` like every other generated module.
