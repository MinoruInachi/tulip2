# Time Bandit 2.1 — reverse-engineering notes

Addresses are the ST's, with the game image loaded at $20000 (extract.py).
Everything here was read from the code and then checked against a Hatari
RAM dump; "unverified" means code-read only.

## Picking this up on another machine

A personal port, not a shipped app: the game's code is Python here, and
EVERY piece of the original's art, maps and text is generated from the
disk image on your own machine and never committed. You need the disk,
`Time Bandit 2.1 - Microdeal.stx`.

What is here:

| | |
|---|---|
| `extract.py` | the three decryption layers: `.stx` -> RAM image at $20000 |
| `level.py` | a level rebuilt from the image (zones, walls, overlay stream, placements) |
| `export.py` | writes everything the app needs into the Tulip drawer |
| `game/main.py` | THE GAME (the Tulip app). Copy it into the drawer |
| `scriptdis.py` | the level-script disassembler (reads `tb_image.bin` in the cwd) |
| `disasm68k.py` | the 68000 disassembler -> `listing.txt` (needs `capstone`) |
| `hatari_drive.py` | drives a real ST in Hatari: keys in, screenshots/RAM out |
| `dumpcheck.py` | step 4 below in one command: walkability, logic words, actors, vars and palette against a Hatari dump |
| `hatari/` | step scripts: `save_title.py` makes the title snapshot, `seq22-36` walk into gates 7, 1, 2, 3, 3 (4A), 4, 5, 6, 8, 9, 11, 11 (1D), 14, 15, 16 |
| `tests/` | headless test modules for the app (see below) |

Setup:

```bash
python3 -m venv ~/tb-venv && ~/tb-venv/bin/pip install pillow capstone
# the app's data, written to ~/.local/share/tulipcc2/timebandit/ (~50 s)
~/tb-venv/bin/python tools/timebandit/export.py "Time Bandit 2.1 - Microdeal.stx"
cp tools/timebandit/game/*.py ~/.local/share/tulipcc2/timebandit/
# then `run("timebandit")` at the Tulip prompt (or the launcher's Yours)
```

For analysis, in a scratch directory (none of it is to be committed --
it is the game's own code and memory):

```bash
python3 tools/timebandit/extract.py disk.stx tb_image.bin
~/tb-venv/bin/python tools/timebandit/disasm68k.py    # -> listing.txt, dis.pkl
python3 tools/timebandit/scriptdis.py                  # hub scripts, as a sanity check
# a title-screen snapshot, once (~25 s of disk load; F1 = keyboard control):
python3 tools/timebandit/hatari_drive.py disk.stx run0 tools/timebandit/hatari/save_title.py
python3 tools/timebandit/hatari_drive.py disk.stx run28 tools/timebandit/hatari/seq28.py --state run0/tb_title_kbd.sav
```

**grep the listing with `-F`.** `$` in a grep pattern is an anchor, and a
search for `#$e9` returns nothing at all until it is literal.

Testing the app headlessly (from `surfer/`, the tulip boot the Makefile
uses; P is the Makefile's TULIP_PATH made absolute, TB the tests dir):

```bash
MICROPYPATH="$P:$TB" TULIP_STDIN=0 \
  SURF_REPL_FEED=$'\nrun("timebandit")\nimport excal\n' \
  SURF_SHOT=/tmp/x.ppm SURF_SHOT_FRAME=2400 \
  ../micropython/ports/unix/build-standard/micropython -X heapsize=64m -c 'import tulip'
```

Lead the feed with a blank line (tulip2 sometimes eats the first
character). A test grabs the running game with
`[m for m in sys.modules.values() if hasattr(m, "Timebandit")][0].Timebandit.last`,
drives `surfer._key` / `surfer.pad(0).set_dpad()` and `task.after`, and
reports with `sys.stdout.write` (print goes to the glass). `excal.py`
is the 16-variant fuzz template; `fuzz.py` is the same for any level,
`TB_LEVEL=8 TB_CELL=46,42` (the entry cell is the hub's exit record);
`still.py` stands in a level for `TB_TICKS` ticks and prints vars and
live kinds (and `TB_CELLS=x,y;...` those cells' tiles and items), to
compare with a dump taken after the same wait; `tbscripts.py` runs every
script a level's cells use, in every variant group, typing answers at
each prompt and reporting any exception -- the fuzz only escapes text,
and resume() swallows errors. Not `scripts.py`: amy/scripts/ is on the
path and `import scripts` quietly imports that.

Porting a level, as it has been done for each one:

1. add `(n, range(16))` to `levels` in export.py; export.
2. survey `leveln_v0.py` + `tbdata.TYPES` for the level's kinds: new
   actor flags, new opcodes (scriptdis.py), exits, teleports, movers.
3. Hatari: poke BOTH `$20256` (cell x, y words) and `$2025e` (units,
   x4, twice) to the cell beside the hub gate (hub `FLAGS` (x, y, k),
   gate k = level k), press toward it, dump RAM (seq23-28). A variant is
   forced with `hatari-debug w $<20862+level> <v>` first.
4. compare: `level.compare()` against the dump, ignoring words with bit
   15 set (items $80nn, script cells $A0|k), counting only cells whose
   WALKABILITY differs -- the rest is random tile variety. Items, live
   actor slots ($233fe, $48 each: cell at +0, kind at +$10) and vars
   ($20658) too.
5. add to `PORTED` in main.py, fuzz 16 variants, screenshot, notes.

Done: EVERY LAND -- the hub (0) and levels 1 to 16, all 16 variants of
each, every one checked against a Hatari dump of at least 1A. What is
left is play, not porting: the text adventures (Ghost Town, the
Sentinel's scroll, Cheops) have only been driven by tests/tbscripts.py,
never solved, and two-player mode was never a goal.

## Loading
- Tracks 8–79 → $20000; plain[t] = raw[t] ^ raw[t+1] (loader in AUTO/BANDIT.PRG).
- $20000: `jmp $25372`. $25372 decrypts $25406..$6d416 in place (LCG ×125,
  swap, xor, rol.w #1, walking down), installs vectors 4/8/9, then
  $25406 is the main flow.
- $27a00 decodes the script/text data $47aaa..$53e30 on the first
  script run: byte = ror(byte ^ rol(key, r), r), r cycling 1..7,0, key =
  the game's own code bytes $25070..$2b59a (wrapping to $25084). In
  extract.py; verified against RAM.
- Runtime disk access is only: copy protection (tracks 2/3 sector 1,
  $28140) and an encrypted save area on tracks 5–7 ($2088c, $28e0 bytes).
- Image map: code $25000–$31800, BSS/screens $32000–$46000 (tile banks
  recoloured at $31df8 and $3a978, cell grid $45aaa), packed-looking data
  $47800–$54000 (scripts + text, layer 3), tiles/sprites $555be–$6d400.

## Title / modes
- Title reads Bconin: ASCII '1' → `$201ba = 0` (one player, one 176×176
  view + logo panel), '2' → `$201ba = 1` (split screen, two 144×112 views).
  F1/F2 cycle each bandit's controller.
- Title: F1 cycles bandit 1's controller JOYSTICK 2 → KEYBOARD →
  JOYSTICK 1. KEYBOARD = the arrow keys. hatari_drive.py --state
  restores a snapshot saved at the title with KEYBOARD already chosen.
- Hatari control socket: `keypress 1` is the CHARACTER '1'; multi-digit
  numbers are scancodes. `key('1')`, not `key(2)`.

## Levels ($28b9e sets one up)
- Table $2b7a0: long per level. 0 = THE TIMEGATES (the hub), then
  Greymoon, King's Crown, Bomb Factory, Major Hazard, Shadowland, …
- Header: +$10 overlay list, +$14 wall bitmap, +$18 zones, +$58/$59
  width/height, +$5b palette, +$7c name. See level.py docstring.
- Per-game level variant: `$24758` (random per level, from $20862),
  `$2475a = 1 << variant`; bits 0/1 of it mirror the map X/Y
  ($2475e/$2475c, applied by $29058/$2906e). The hub is never mirrored.
- Cell grid: $45aaa, 64 words/row. Low byte tile; high byte object
  ($20|k gate flag k, $40|k teleport, $60|k record, $80|k dynamic
  overlay tile k in the bank at $434f8).

## Tiles
- 280 tiles at $555be + n·128: 16×16, 4 interleaved bitplanes.
- Autotile: walls by 4-neighbour mask → category ($29132, or $29142 for
  the bush base $3a) → zone variant; floors random of 8. RNG $2921c:
  x = x·125, return x>>3, seed $24526.
- Overlay codes ≥ $ec are composited over the floor through a mask at
  $5fafe + (code-$ec)·32 into dynamic tiles.

## Timing and movement
- $28820 waits one VBL (and spins the RNG); the main loop is 3 VBLs a
  tick, measured in Hatari as exactly 1 unit per 3 VBLs. On a 50 Hz ST
  that is a 60 ms tick; at 60 Hz -- a US ST, MichTron's market, and
  Hatari as it runs here ("RGB 60 Hz", 55 VBLs a 0.9 s read) -- 50 ms,
  and the whole game is 20% faster. The port used 60 ms until
  2026-09-26 (Brian: "the ranks don't go up as fast as the real game");
  it is 50 now.
- Positions are in UNITS, quarter cells (4 px): player struct $2023c
  (player 2 $2034a), +$1a/+$1c cell, +$22/+$24 units, +$2a/+$2c the
  fraction, +$2e dir (0 up 1 right 2 down 3 left, handlers $26b18),
  +$30 wanted dir, +$38 score (cubits), +$4c speed (1), +$42 key held.
- A turn onto the other axis happens only when aligned with it; letting
  go finishes the step into the next cell and stops (measured).
- Entering a new cell checks it first ($26c48): tile < $92 blocks; $eb
  rubble blocks; $ec..$ef arrows block moving against them; $f0..$f3
  treasure (score +10 each, escalating), $f5 key (+15), $f4 lock (needs
  a key, +25).
- Standing in a cell ($26dc2): high byte bits 14..13 = 1 → run script k
  ($20|k), 2 → teleport k ($40|k, $24d20), 3 → exit k ($60|k, $24da0);
  tiles $e7..$ea are further triggers (unread).
- The bandit's 18 frames: 0-2 back (up), 3-5 front (down), 6-11 facing
  right, 12-17 facing left (confirmed by playing the port; mirror-pairs
  7-11 <-> 13-17). Animation 5 of $31308 is NOT his walk -- its side
  row mixes 10-11 with 12-15. Which animation he really uses is unread. Player 2's frames are player 1's + 18.

## Shooting (read, then measured in Hatari off the title snapshot)
- Keyboard fire is space (scancode $39 → bit 7 of $2505e, the keyboard
  "stick" byte; arrows are bits 0-3).
- Cooldown +$40 ($26940): -1 a tick; on running out with fire held it
  reloads to 3, and $29fe0 spawns a shot that tick if one of the
  player's two slots at $2336e / +$48 is free (player 2: $24496). So a
  shot every 4 ticks while held.
- A shot is actor kind 0 (1 for player 2): the player's dir and units
  (rounded down to even), life +$20 = 12. It moves 2 units a tick, life
  -1 a tick, dies at 0 -- 24 units, six cells. Into a wall it does not
  move and is freed a few ticks later. Frames 50 + dir*2 + (step & 1)
  (animation 0). Shots only test actors of kind >= $2a, so the hub's
  gates cannot be hit.
- The stick is read as 8 directions; $246d8 maps (current dir, stick)
  to a 4-way dir. With fire held, a direction turns the bandit instead
  of walking him (input handler $2685e). The port does the turn; the
  8-way table is not ported yet.

## Monsters, items and hits (read, checked in Hatari in THE SENTINEL)
- Level header lists, (x, y) byte pairs picked by a per-variant mask
  (variant bits 2-3 choose which of four; variant 0 = the first):
  +$00 spawn points (long masks +$30), +$04 keys $f5 (word masks +$40),
  +$08 locks $f4 (+$48), +$0c treasures $f0-$f3 random (+$50). Header
  +$5c: 32 bytes of monster kinds, 8 per variant group, picked rand&7.
- Spawn ($29976, called from $27f2e): every 16 ticks in variant 0 (8 in
  1-9, 4 from 10), at the next spawn point in rotation, while a slot is
  free among the first (spawn points + 15). A new monster waits $34 = 35
  ticks (20 from variant 4) before it moves; dir and anim step random.
- Speed: type longs 5/6 are a 32-bit mask ANDed with a one-bit rotor that
  rotates every tick ($24718); variant 0 away from the hub also ANDs
  $55555555 for the first 1800 ticks and $11111111 for the first 500,
  and the mask is rotated by the spawn tick so monsters are staggered.
- Mover ($29b08): decisions only on a whole cell. rand bit 5 set: keep
  going. Else in the 16-tick halves where tick bit 4 is set: chase --
  along y unless on the player's row, then along x; otherwise rand&3.
  Blocked ($29e7e): tile < $92, $c9, a lock, an arrow against, and for
  kinds > 2 the tiles $dd..$e6 -- then a random new dir.
- Animation rows are indexed by dir (up, right, down, left) for
  monsters -- animation 5 is the SNAKE's walk (kind 57). Frame = type
  frame + ANIMS[type anim][dir*8 + step], step +1 a tick, &7.
- Shot vs monster ($2a05a): within 2 units both ways → the monster
  becomes kind 10/11 (alternating) for 8 ticks, player score +$7a (2).
  Tile 142 hit by a shot becomes 147 ($29f00) -- a shootable wall.
- Monster vs player ($2a326): within 2 units (1 for kinds 2, 6, 7) →
  lives ($34, 14) -1, the monster's hp $42 -1 (0 → it goes), a burst
  (kind 12, 6 ticks). Out of lives the bandit becomes a SHADOW ("YOU'RE A
  SHADOW", outline frames 36-49). A power-up ($2473a) makes touching eat
  monsters for 10n points instead -- not ported.
- Items on entering a cell ($26c48): key if not already holding one
  (+15), lock needs the key (+25), treasure +10n escalating. Overlay art
  is the tile with its mask at $5fafe + (code-236)*32, set bit = clear.
- CHEOPS' CURSE (level 10): 64x62, palette 7, entered at (11, 26),
  exit (16, 3). Doors (6,39)/(24,39) in and out of the pyramid; the sun
  ring round (27-31, 42-45); from 4A altars, Apep and an INV command.
  1A checked against a Hatari dump: grid, pickups and the variables
  after its setup script all match.
- THE GUARDIAN (level 12): 64x64, palette 7, entered at (26, 21). The
  Sphinx's riddle (answer MAN, 5000 cubits; wrong, and four spirits,
  kind 100, rise), push-cell conveyors, arrow mazes, snake trains from
  2A. 1A checked against a Hatari dump: grid and pickups match.
- THE SENTINEL (level 13): 64x62, palette 7, entered at (5, 9); WAY OUT
  exit at (0, 2) → hub (11, 5); 26 teleports (holes/ladders); scripts:
  two pressure plates (step on (5,51) / (36,46) var[44]=2 times without
  touching the reset cells) open (4,51) / (36,45); script 3 is the
  hieroglyph scroll -- "GET ANKH" for 1000 cubits (text adventure, not
  ported). Variant-0 monsters: snakes (57) and floating eyes (60).

## Variants ("1A".."4D") and the text screen
- $20862[level] is the level's variant v, 0..15, +1 each time you LEAVE
  it ($27c0e), shown as digit (v>>2)+1 and letter "ABCD"[v&3]. At load
  ($28c08): $2475a = 1 << v (the overlay list's $ff masks), bit 0 → y
  flip ($2475c), bit 1 → x flip ($2475e), bits 2-3 pick the placement
  masks and the monster group. Spawn every 16 ticks at v 0, 8 at 1-9, 4
  from 10; a new monster waits 35 ticks at v <= 3, else 20.
- A flip ($29058 / $2906e: x' = W-1-x) applies to the bitmap, zones,
  overlay cells, teleport targets, placement lists and a script's
  set_tile / teleport (move_rel negates); exit records are stored
  unflipped and the DESTINATION's flip applies. $292ee swaps facing
  tile codes and $2923e / $292aa nudge multi-cell anchors -- level.py
  has both tables. Verified: THE SENTINEL 1D's grid and pickups match a
  Hatari dump cell for cell (bar random variants).
- Sentinel 2A+ adds the hieroglyph scroll at (19,19) (script 3), two
  teleports, and kind-6 fireballs (extra bytes: wait, dir, step; they
  bounce, flag $40, and hurt from 1 unit).
- Text ($2b312): 40 columns of 8x10 glyphs, fonts at $691be / $6965a /
  $69af6 (codes 4, 5, 6; 6 default), 20 bytes a glyph from ' ', two
  layers a row. Colour byte: high nibble pens layer 1, low nibble layer
  2, ORed into the TEXT palette $30df2 ($2b cyan, $37 red, $11 green).
  Controls: 1 newline (x = margin, y += line, default 12), 2 c colour,
  3 x y at (x in columns, y in pixels; sets the margin), 4-6 font, 7 c
  line height, 8 blank to column 40, 9 clear to y 178, $a clear screen.
- Input ($274b4): op 6/7 (maxlen, item): upper-cased printable keys,
  backspace, Return. Esc ends the whole script ($275d4) -- op 7 treats
  it as Return. maxlen 0 waits for Esc. Opcodes 0/1 print "PRESS ESCAPE
  TO EXIT..." ($24c0b, keyboard controller; $24be9 for joysticks).

## The level's own script, and what the engine puts in the variables
- $2799c is in the main loop: EVERY TICK the level's script runs from its
  first byte (before the player moves). Each one opens with "if var 3 ==
  0: set up" and sets var 3 = 1, and level setup ($28b7a) zeroes var 3
  and 4 and sets the constants var 253 = 0, 254 = 1, 255 = 2. var 1 is
  the variant ($28c24; in the hub, $20858 = times the hub was left),
  var 0 the player (1 or 2). A script cell ($27908) also sets var 25/26
  = the player's cell, unflipped.
- Script cells fire from $26dc2 every tick while he stands aligned on
  one, then not for 45 ticks ($70); moving or leaving resets that, and
  op $27 clears it (Cheops' sun ring fires every tick).
- Ops found in Cheops: $13 n loses n+1 lives ($2a4b0); $14 switches
  player (var 0 ^= 3); $22 kind x y spawns with a random dir, $23/$24
  the same with a 21-tick fade-in, $25 kind x y dir with dir remapped by
  the flips ($26f7c); $26 n adds n ticks of SAFETY ($48), not lives; $20
  item pos byte.
- Actor type flags, word 4 of $31588 (high byte tested at $2e, low at
  $2f): $0100 hit points = word 7; $0040 bounce off walls; $0010 a shot
  turns it to roll the shot's way (Cheops' cubes, kind 69 -- they wander
  like monsters and cannot be killed); $0004 shots reflect; $0001 hunts
  the player; $0400/$0800 straight / follower movers. Kinds under 42
  without bounce vanish at a wall (kind 5, Apep's missiles).
- Touching a monster: a burst actor at it, its hit points -1 (gone below
  zero, else 15 ticks before it can hurt again, $40).

## More movers (found in THE GUARDIAN)
- The type table has 135 entries ($31588..$31df8) and there are 20
  animations ($31308..$31588); export.py carries all of them.
- Hunters ($0001, e.g. kind 107): the player keeps a 32-cell trail, a
  ring of (x<<8|y) words at player-$80 indexed by +$68 ($27d28, a cell
  pushed when it changes). A hunter standing on a trail cell steps to
  the next one ($29d86); off the trail it is an ordinary monster.
- Straight movers ($0400, train heads 72-74) never choose; blocked, they
  try one turn at random, the other, then back ($29f36) -- and move on
  that same tick. Followers ($0800, bodies 75-77) take the dir the actor
  in the slot before had on arriving at its cell ($44) -- so a train
  must be spawned in consecutive slots, which the scripts' op $25 runs
  do. Killing one adds 1 to var 4 ($20660).
- Every jump ($27b58: holes, ladders, script teleport and push) gives 30
  ticks of safety ($48) and 3 of no steering ($4a). Guardian's arrows of
  push cells are scripts of op $27 + move_rel, one cell a tick.
- set_tile replaces the cell's whole word, so it also removes a pickup
  standing there (Guardian 1A's setup clears three that way).

## Scripts ($26f36)
- Header +$1c = script bytes, +$20 = table of word offsets into them.
- 46 opcodes, table $26e50; operand lengths at $26f08. Op 3 is inline
  text (zero-terminated; controls 1 newline, 2 c colour, 3 x y at,
  4..6 font, 7 c, 8/9 clear, $a clear screen), op $c a byte + zstring.
  $08/$09 are IF (var/item compare; cond 0 eq 1 ne 2 lt 3 gt 4 and),
  skipping to the matching $0a. $15 goto, $16 call, $17 return, $1a/$29
  exit k, $18/$19 teleport, $1d score, $21 set tile, $2a sound.
  Variables at $20658 (words), items at $203d8 (20-byte strings).
- The scratchpad's scr.py is the disassembler; it belongs in tools/
  once the text-adventure lands need it.

## Sprites / actors
- Actor slots at $233fe, $48 bytes each ($29930 finds a free one).
- Sprite-type table $31588, 16 bytes per type: first word = frame index;
  frame art at $5fd3e + i·128 (16×16×4 planes), mask at $5d5be + i·32.
- Coordinates are in quarter-cells (cell << 2 → 4 px units).

## Hub (level 0), all verified against the live actor table
- Gate k (1..16) = flag k = script k: `if var[8+k] < var[253]: goto 33`
  ("THERE NO LONGER EXISTS A GATE TO THIS PLACE"), else exit k → level
  k at the exit record's entry cell. Flag 0 (the sign at 12,9) is the
  TIMEGATES JOURNAL, save/load. Walking onto the Sentinel gate in Hatari
  changed level (seen). King's Crown's gate is two cells; two gates wear
  the same lion (kind 34) in the game's own data.

- 26×21 cells, palette 4, zones 5 (sky: swirl walls 88, floors 157–160)
  over rows 0–5 and 6 (bushes 58–61 on grass 183) over rows 6–20.
- Start positions: $2085a = (5,5) player 1, (19,5) player 2.

## THE EXCALIBUR (level 7)
- 60 scripts, palette 12 (all black in the header's own table — the
  real colours come ONLY from op $11 runs, in script 29). Two lighting
  states, both baked by the exporter: `_s0` dim (var32 = 0, the start;
  byte-exact against a Hatari dump) and `_s1` normal. `USE CRYSTALS` at
  the engineering console (script 6/39, needs the crystals item and
  var38 >= 0) sets var32 = 1 and calls 29, which also opens tiles 181
  at 32..34,1..2 and 32,16.
- Tick script: var17 is a clock (`if var17 < var16 (=64): var17 += 1`),
  and each wrap bumps var18 through 1, 2, 0, spawning a wave of crew
  monsters with op $23 (fade-in): kinds 90/89/128/86, then 93/92/86,
  then 89/93/85/85. So var17 in a dump is just "ticks since the last
  wave" — Hatari's 44 against our 4 was timing, not a bug.
- Then var1 (variant) 1/6/11 sends you to the level's own exit 1 with
  levelvar 7 = 4/9/14 — the ship skips variants on re-entry.
- Kinds: 42-56 hunters, 69/70 cubes, 92/93 shooters (flag $08), 110
  splitter (4 x kind 42).
- MicroPython's bytes has no ljust: item strings pad with pad20().
- Each land's text has its own font, and nothing in the level record says
  so: the lands screen ($255da, a font code + at x y + name per land)
  prints every name in its land's font, and $246cc (the font pointer,
  written ONLY by text codes 4/5/6) keeps it into the land. Hatari: the
  Excalibur $691be (4), Sentinel/Guardian $69af6 (6), hub $6965a (5).
  Exported as tbdata.LAND_FONTS; Cheops' own scripts set theirs anyway.

## CASTLE GREYMOON (level 1)
- 64x54, palette 2 (no script palette changes), 63 scripts of adventure
  text; every opcode it uses was already in the VM. Entered from hub gate
  1 at 7,31 (the hub's exit record; Hatari agrees).
- Monsters 57-61, 94-96 are all flag 0 (plain movers). Kind 71 is a
  pushable ($10) block and the level lists THREE of them on one cell
  (58,1 in 1A); the game does too -- they spread out on their own.
- The per-tick script counts var17 up to var16 (225) and every lap fades
  in three kind-101 monsters. var41 is scratch: every reader sets it.
- THE COMPOSITE OFFSET IS SIGNED. $31212's offsets are byte distances in
  a 128-byte row, so -2 is the cell to the LEFT; decoding with a plain
  divmod made it 63 cells right, one row up. Tile 118 drags a 115 to its
  left, which never appeared (43,26 in 1A). After the fix, Greymoon,
  the Guardian, the Excalibur and the Sentinel have ZERO cells whose
  walkability differs from their Hatari dumps (the rest is random
  variety within a family).
- Grid words with bit 15 set are logic, not tiles: $80nn is item n of
  the level's overlay list, $A0|k.. is script cell k. Don't compare their
  low byte against the drawn map.

## OLD BOMB FACTORY (level 2)
- 32x46, palette 5, ONE script and no script cells: an action level.
  Entered from hub gate 2 (4,8) at 12,16. Hatari agrees on the entry,
  every item word, and has zero walkability differences.
- Bombs are kinds 62-68 (anim 8): 62 plain, 63/65 shrapnel ($02), 64/66/
  68 hunt + shrapnel ($03). 1A starts with four kind-64 bombs, TWO PER
  CELL (15,8 and 16,9) -- the level lists each actor twice and the game
  spawns both (Hatari slots: four kind 64). Groups 2-4 add 18 wanderers
  (57-59, six each, again in pairs).
- Item words index the level's own overlay list in stream order ($8000
  = the first overlay code seen), so they are not tile numbers.

## KING'S CROWN (level 3)
- 64x64, palette 2, 6 scripts. Entered from hub gate 3 (10,15 / 11,15)
  at 10,13. Two exit records: 0 to the hub, 1 back INTO King's Crown at
  10,13 -- script 0 (26,6) asks the spirits' number, `TEN`, and sends
  you there as variant 10 (3C). Script 2 at 9,16 is the story; the
  king's reward (script 4, answer YES) is 1000 x 10 cubits.
- The setup script, on a first visit (var1 = var253 = 0), set_tiles
  24,1 and 12,7 to floor: that removes one key and one lock, and Hatari
  1A has exactly the four items that leaves.
- Group 4 (4A-4D) is the spirit chamber: 16 MOVERS of kind 8 (glaives:
  flags $160 = hit points 120, bounce, never despawned), each with a
  start delay and direction in its 3 extra bytes, plus ten kind 100
  (hit points 4). Hatari 4A (variant poked at $20865 = 12) has the same
  16 + 10 live, the same items, zero walkability differences.
- Test harness: in tulip2 the first fed line can arrive with a stray
  character (`arun`); lead SURF_REPL_FEED with a blank line.

## MAJOR HAZARD (level 4)
- 64x64, palette 13, 2 scripts, no script cells. Hub gate 4 is 20,7 and
  its exit record enters at 0,0 -- which is a TELEPORT to 57,49, and
  Hatari lands there. The port now follows a teleport under the bandit
  when a level loads.
- The level places 24 kind-9 actors on 24,1 (and 20 in groups 2-4). The
  loader spawns every $FB actor ($29612) and gives a non-mover a 12-tick
  counter ($29670); five seconds in Hatari has none of them left and
  their slots reused. So a placed kind under 24 is transient in the
  port (an effect, 12 ticks), not a still picture: gates are 24..41.
- Kind 6 movers (bounce $40) grow with the variant: 4 in 1A (Hatari
  agrees), 12/15/17 in 1B-1D, 33 in group 2. Row 41 is a chain of
  teleports two cells apart, a conveyor.
- Hatari 1A: zero walkability differences, every item in place, vars
  as the port (41 = 11).

## OMEGA COMPLEX (level 6) -- and colour cycling
- 45x45, palette 12, entered from hub gate 6 (20,10) at 22,32; one exit
  record at 22,34 behind a lock (WAY OUT). Hatari 1A (seq29.py, which
  also saves tb_omega.sav in the level): zero walkability differences,
  every item word (the three $80nn at row 22 are its arrow overlays,
  239 then 237 in stream order), the same eight kind-84 actors.
- Header +$20 is ZERO: no script table, so no script cells -- only the
  per-tick script at +$1c ($2d89c, in the CODE segment). The survey and
  the exporter both read a table through the null pointer; export.py
  now writes SCRIPT_OFFS = [] for it.
- Palette 12 is stored all black and a level's palette is a POINTER
  into that table ($28fea -> $247bc), so op $11 writes it IN PLACE
  ($273d6 through $24c6c). Omega's tick script paints all sixteen
  entries on its first tick, then per-variant blocks override some
  (var1 against 253/254/255 and var41 = 3..10). level.setup_palette()
  runs that block for a variant; its result IS the level's base state,
  named _l6_<crc> so it cannot clobber the Excalibur's palette-12 '' atlases.
- COLOUR CYCLING ($2855a, once a game tick): a NEGATIVE palette word -n
  shows row n of the table at $30fba (24 bytes a row, 12 colours), at
  phase $24c66 (+2 a call, wrapping at $18). Measured in Hatari: the
  phase steps every tick in play and entries 12-15 go 700/000/200/740
  (rows 1-4). Palettes 14/15 in the table are really cycle rows read as
  palettes. level.pal_word() keeps a negative word whole (it used to be
  masked with $777, which baked the Excalibur's cycling lights WHITE);
  export bakes phase 0 into every image and writes, per cycling entry,
  an A8 mask of the map (level<n>_v<v><sfx>_c<i>.png); the app stacks
  one mask sprite per entry over the map and retints it every tick
  from tbdata.CYCLE. Sprites, tiles and items show phase 0 only.
- Kinds: 42-56 hunters/wanderers (flags 0001, 0009), 84/86 wanderers,
  91-93 shooters -- all already in the engine from the Excalibur.
  tests/omega.py fuzzes all 16 variants.

## HOTEL CALIFORNIA (level 8)
- 48x64, palette 5 (shared with the Bomb Factory; its entry 15 is a
  CYCLING word, -4, so both levels cycle it), 11 zones. Hub gate 8 is
  8,7 (seq30.py stands at 7,7 and presses right); enters at 46,42.
  Hatari 1A: zero walkability differences, key/lock/treasures in place.
- No script table again ($20 = 0), tick script at $2e7fe: var41 counts
  ticks, every 25 it rolls a letter A..D (op $1c on item strings) and
  fades in (op $23) a kind-99 wanderer at one of (32,8) (24,10) (24,15)
  (32,15). 4A also places twelve 99s. Monsters 57-59 and 94-96 are
  Greymoon's. Nothing new for the engine.
- One overlay writes tile 96 at x = 48, one past the grid's width; on
  the ST that is row 23's hidden columns and it stays off screen even
  mirrored, so level.py's warning is harmless here.

## DARKSIDE DARE (level 9)
- 32x41, palette 8 (entries 12-15 cycle, rows 1-4), 2 zones. Hub gate 9
  is 8,3 (seq31.py: stand at 7,3, press right); enters at 1,4. The dare
  is DATA, not a mechanic: the maze walls are drawn in colour 9, which
  palette 8 makes black on a black floor, so only the red border shows
  -- the port gets it for free. The maze itself is 519 cells of tile 235
  ($eb), and walking INTO one lights it ($26d66, in the step check
  $26c48): the cell becomes a wall $8f..$91 at random ($2921c & 3,
  retried on 0) and the score goes up 1; it stays lit. Brian caught it
  in Hatari ("bump into an invisible wall, it lights up and stays");
  the port treated $eb as a plain wall until 2026-09-26. tests/dark.py.
- Tick script is a bare `end` at $30df0 (no table). The exit record MOVES
  with the variant group: 30,10 / 1,21 / 15,38 / 30,22, each behind its
  own lock. Monsters 87-90 wanderers, 91-92 shooters (flag 08).
- Hatari 1A: zero walkability differences, key/lock/treasures in place.

## GRIDVILLE (level 11)
- 64x46, palette 3 (12-15 cycle), no script table; hub gate 11 is 16,7
  (seq32.py: stand at 17,7, press left), enters at 39,14. Exit 60,33
  behind a lock per variant group.
- Tick script ($2ddb3): on the first tick of any variant but 1A (var1 >
  var253), op $25 lays a train from 2,2 -- head kind 72 and nine kind-75
  followers -- the Guardian's mechanism, already in the engine.
- 112 dots (tile 233), under Shadowland's 181, so they only score; the
  arrows (236-239) sit on teleport cells, which is where the $C0nn logic
  words come from (a teleport flag AND an item).
- The overlay stream's per-variant masks ESCALATE within a group: 1B
  adds three splitters (110), 1C two cubes (69), 1D five kind-6
  fireballs and a kind-93 shooter. Hatari 1D (seq33.py pokes $2086d = 3)
  has exactly those live, plus the train. Zero walkability differences
  in 1A and 1D.

## WELKIN ISLAND (level 14)
- 64x64, palette 11 (12-14 cycle rows 10-12, 15 row 4), one zone. Hub
  gate 14 is 16,3 (seq34.py: stand at 15,3, press right); enters at
  22,4. The exit moves with the variant's flips; locks multiply per
  group. Monsters 115-118 and 122-124, all plain (the swirl is a 122).
- 92 WARP HOLES: script cells, all script 0 -- item 2 = 'A' + rand % 17
  (op $1c), and A..J each teleport (op $18) to a fixed spot; F only
  when var1 > 7 (4A up), K..Q do nothing, so a hole can fail. Script
  table entry 1 is junk no cell uses.
- 101 TRAPS, tiles 231/232 ($27b26 from the arrival handler $26e2e):
  if player word 0 (the SHADOW flag, set by $2a4b0 when lives run out)
  is clear, the cell becomes $9d (157) and $2a4b0 takes a life -- with
  no safety ($48) check. Measured in Hatari (probe_trap.py from
  tb_welkin.sav): stepping 14,19 -> 15,19 turned $e8 into $9d and lives
  14 into 13; tests/trap.py gets the same in the port. The port has no
  shadow, so INVINCIBLE keeps the life and the trap still springs.
- Hatari 1A: zero walkability differences; all 92 script cells and 101
  traps in the same cells; key/lock/treasures in place.
- THE BANDIT SLIDES here, and it is animation, not physics: the one
  level-14 test in the player code ($27d98, `cmpi.w #$e, $24756`)
  clears the walk frame $3a, so he keeps frame dir*8+0 (his standing
  pose) while moving. Steps, speed and stopping are unchanged -- the
  input path ($2685e) has no level-14 case at all. MEASURED
  (hatari/probe_slide.py): Welkin 21,41 -> 40,41 held, $3a read 0 at
  every sample and he stopped the moment the key went up (finishing
  into his cell); Ghost Town 5,12 at the same ~3.5 cells a sample read
  1, 3, 3, 0, 2, 3, 5 and stopped the same way.

## UNDERWORLD ARENA (level 15)
- 64x49, palette 2, 7 zones, 35-entry script table (33 and 34 decode
  mid-instruction: junk no cell uses -- 34 is where the exporter's one
  "palette state" comes from, harmless). Hub gate 15 is 13,16 (seq35.py:
  stand at 13,15, press down); enters at 14,10. Two exits in 1A.
- MARGH'S COUNT (var 4, $20660) goes up on SHOT ($2a134) AND ON
  CONTACT ($2a44a) -- a piece run into is counted before it loses its
  hit point, and costs a life as usual. Script 1 (the red star) wants
  var 4 EQUAL to the worm's length (10/14/18/24 by variant group, 4x ->
  24), so a piece that dies uncounted shuts the exit for good. The
  port counted only shots until 2026-09-26 (Brian, 4D: killed them
  all, "MARGH STILL LIVES"). The same contact code sets var 8 for
  kinds 111-114 (type flag $200) and does them no harm. tests/margh.py
  shoots half, rams half, reads 24 and walks onto the star.
- Tick script: setup (script 32, reached by goto) builds THE MARGH WORM,
  a Guardian train -- head 72/73/74 and 9/13/17/23 followers 75/76/77 as
  the variant grows -- then every lap of var17 up to var16 (130) fades in
  a pair of wanderers at fixed spots, cycling on var18. Script 1 counts
  worm segments killed (var4, which the engine bumps) against a
  per-variant target: "MARGH STILL LIVES!" until then. The gauntlet
  cells (3A+) are text, set_tile bridges, bonus scores and runs of kind
  9 missiles (op $25 with a direction; a sub-42 kind vanishes at a wall).
- PLACED ACTORS ARE NEVER DESPAWNED. The $FB loader ($29612) sets bit 5
  of $2f ($2963c) on every actor the level places, whatever its type's
  flags. Found here: Hatari 1A had all sixteen kind-102s (type flags 0)
  with $32 at 250, the port had dropped ten at 225. Fixed in
  load_level for every level; fuzz of 4, 11, 12, 15 clean after.
- Hatari 1A: zero walkability differences, every item; tests/still.py at
  tick 250 gives the dump's exact vars (17 = 118 vs 119, one tick) and
  live kinds {102: 16, 72: 1, 75: 9, 57: 1, 58: 1}.

## GHOST TOWN (level 16)
- 64x64, palette 5, 11 zones, 42 script cells, a text adventure over a
  map: a box of nine dials that bridges the tar pit, an outlaw's bones
  with a stamped letter, a diary's number sequence, ghosts asking you to
  lay their bones to rest, the Lost Maverick Mine and a cemetery sign.
  Hub gate 16 is 5,10 (seq36.py: stand at 6,10, press left); enters at
  1,8. Every opcode was already in the VM.
- THE SCRIPT TABLE IS A FIXED 64 WORDS, and an unused slot points at the
  table itself. Ghost Town's 30 and 31 are unused with real scripts in
  32..63 (its tick script does goto 56 and call 41); the exporter
  stopped at the first unused slot and dropped them all. The HUB had the
  same loss: its 17 is unused and 33 is "THERE NO LONGER EXISTS A GATE
  TO THIS PLACE", which the port could never show. export.py reads all
  64 now; the hub message renders and a gate still exits.
- Its setup set_tiles doors shut (148 -> 111/113 at x 15-16, 21-22) and
  clears three of the four listed keys, so level.py (pre-script)
  differs from a dump in those cells; tests/still.py after one tick
  matches the dump cell for cell, and the vars. All 42 script cells in
  place. Spawned ghosts 129-131 arrive from 1B.

## SHADOWLAND (level 5) -- Pac-Man
- 19x22, palette 6, ONE script (the prize) and no script cells. Hub gate
  5 is 12,11; enters at 8,15. Row 10 wraps (teleports 1,10 <-> 17,10).
  Hatari 1A: zero cells differ, the same four ghosts (78, 81: $20 never
  despawned; 81-83 also hunt).
- The dots are TILES and the engine eats them in its arrival handler
  ($26e2e, reached for the cell the bandit has just entered):
  233 dot ($27ab2): score +1, tile -> $92, $24722 += 1.
  234 pellet ($27adc): score +5, tile -> $92, $24722 += 1, and
       $2473a = 130 - 6 x $24758 (the VARIANT), counted down in the VBL.
  $24722 reaching $B5 (181 = 177 dots + 4 pellets) LEAVES by exit
  record 0, COMPLETED ($27ac8 -> $27b12): measured in Hatari
  (hatari/probe_dots.py), the hub at 11,10 with $20874[5] = 0. It does
  not run script 0 ("2500 CUBITS!!", var 6 += 128), which the port did
  until the journal; what triggers the prize on the ST is still unknown.
  $24722 is cleared by every level load ($28bb0).
  231/232 ($27b26): a player stepping on one turns it into 157 and
  loses a life ($2a4b0) -- ported with WELKIN ISLAND, see there.
- Power ($285d2, VBL): while $2473a runs, palette colour 15 := $007 --
  the ghosts go blue -- flashing on bit 2 for the last 25. Contact with
  power on ($2a3d2) EATS the monster: combo $2473c up to 4, score +10 x
  combo, and it becomes kind 14 + combo (the score pictures, frames
  158-161) for 30 ticks. The ghosts do not flee; only contact changes.
  The exporter bakes a `_pw` palette state (colour 15 = $007) for any
  level with pellets.
- grep the listing with -F: `$` in a pattern is an anchor, and every
  search for `#$e9` came back empty until it was literal.


## The TIMEGATES JOURNAL (hub script 0, the sign at 12,9)
- Script 0 ($47d77): the title, op $28 (the page), "ENTER S TO SAVE OR
  L TO LOAD", a line into item 2. S: a buffer 1-6, op $2c, "GAME SAVED
  TO BUFFER n". L: op $2d [2, 0] -- success restarts the game from the
  buffer; failure leaves "B" in item 0 (EMPTY BUFFER) or "A" (the other
  player count's buffer). Scripts 30/31 are the retry loops. var 43 set
  is the game won (the ending text instead).
- Ops are LONGS at $26e50 (`lsl #2`): $28 $27126, $2c $26fda (slot =
  (char & 7) - 1; $6d0 bytes of $201ba to $2088c + slot*$6d0, then disk
  tracks 5-7, encrypted), $2d $270be (magic $12345678 at slot+$6cc and a
  matching mode word; success copies back and `jmp $25434`), $1a $278dc
  (exit, d2=1), $29 $278e8 (exit, d2=0).
- COMPLETION: $20874[level] ($ff at start) := the variant $20862[level]
  when a level is left with d2=1 -- its exit cell ($26dc2 -> $27bc2),
  op $1a, or Shadowland's 181st dot. The page ($25754) prints each land
  as a label, digit (v>>2)+1 and letter (v&3)+A in colour $46 (three
  spaces when never completed), then its name in $37; five '=' rules;
  17 opaque 16x16 gate pictures ($6843e, offsets $256f8, frames
  $2571a); the artifacts one per set bit of player +$7e (var 6) from
  $5d0be + bit*128 at 32,30 stepping 16, or "(NO ARTIFACTS)".
  export.py writes all of it as T.JOURNAL.
- The port saves to the app's own data (`journal` -> slot -> snapshot:
  level, variant, cell, vars, visits, completed, palettes, score,
  lives, keys) rather than a disk image, and a load raises Restart out
  of the script so the game restarts from it. tests/journal.py drives
  save, an empty load and a real load, and leaves the page up; it
  matches Hatari's (run37) pixel layout.
- A Hatari save writes an overlay `<disk>.wd1772` BESIDE the .stx a
  snapshot was made from -- run save probes on a copy.

## The right-hand panel and the RANK
- Layout ($2a896, player +2/+4 = text column 24, y 115, font 4, the
  LEVEL's palette): CUBITS: in $46 at dy 0, the score after it; a man
  per life at dy 12 -- the font's '*' ($2a6ca, animated one at a time
  toward $34); the rank name and " (n)" at dy 25 ($2a7f0); the icons at
  pixel 192, y 153 ($2a9fa): two key slots ($26730, key $5d03e) then
  one per set bit of var 6 ($26792, from $5d0be + bit*128). The level
  name is under the view at 0,188 in $37 with "(1A)" in $21. The port
  puts the name at the top of the panel (the view is full height).
- THE RANK ($2a716, every tick except hub, SHADOWLAND and 17): a ring
  of his last 32 cells and ticks in each (player -$80/-$40, index +$68;
  15 on arrival, +1 a tick centred, cap 30000; reset at level entry
  $28f2c to 32 x cell 0/16, index 31). Lingering ($2a810) = sum over the
  ring, newest first, of ticks x DIST_W[manhattan] (if under 12, else
  ticks bare) / AGE[31..0], cap 30000. A step = how many of the words
  from $2525c it is under (3100 2400 1800 1400 975 775 675 625 600,
  then a 0): 0..8, and 9 -- under 600 -- becomes 4. Rating (+$72, 450
  at a new game) += step + the rank's drift (-7..-3), clamped 0..1000;
  the rank (+$78) is the first of PSYCHOTIC 967, FOOLHARDY 901, FEARLESS
  801, DARING 667, BRAVE 501, AVERAGE 334, CAUTIOUS 201, POKEY 101,
  COWARDLY 34, WIMPY 0 it reaches, and its multiplier (+$7a: 5 4 4 3 3
  2 2 1 1 0) is what a shot kill adds to the score ($2a15e) -- x10
  cubits, the " (n)" on the panel. Measured (hatari/probe_rank.py):
  standing still in Welkin the rating fell ~3-4 a tick from 400 down
  through CAUTIOUS, POKEY, COWARDLY to WIMPY, and the ring at the
  snapshot was slot 0 his cell at 321 ticks, the rest 0/16.
- Verified per tick: a breakpoint on $2a776 (hatari/probe_rankbp.py,
  logging d0/d1 and the player struct) against the port's lingering()
  and step over 181 ticks of pacing -- 0 mismatches, and the ring fills
  the same (16 a cell walking, 15 + a tick standing). So a rank that
  moves slower than the ST's is a CLOCK, not the formula; see Timing.
- The step's quirk makes it a pace, not a sprint: very little
  lingering scores 4, which only holds AVERAGE; 600-975 scores 5-8.

- THE LOGO ($259d6): 98 rows of 7 16-pixel blocks (112 px) from
  $6c4b2, 4 planes interleaved a word each, copied to screen block 12,
  y 0 -- the top of the right side, where a second player's panel
  would otherwise go -- with the credits under it. In the level's
  palette like the rest of the panel; export.py writes it as
  T.HUD["logo"]. The port draws it at 2x over the panel, and the level
  select and cheats moved into a DEBUG modal under it (the game is
  paused while it is up; tests/debugmodal.py taps through it).
- A THIRD CREDIT, the port's (credit.py): "TULIP PORT:" in the labels'
  4x7 capitals and "Brian Whitman" in the names' script, appended under
  the logo's 98 rows (T.HUD["logo_h"] is 118 now). Letters the logo has
  are CUT from it (P R O I : from PROGRAMMING, B i from Bill, a r from
  Harry, n from Dunlevy); T U L and W h t m are drawn in the same
  strokes. The panel sits at the view's foot with the DEBUG button, and
  the spare height goes between the signatures and the level name.

## What ships: 41 MB -> 7.1 MB
- The game BUILDS each level's map and its colour-cycle masks at load
  time (Timebandit.build_level): tiles.bin is every tile's 256 palette
  indices (64 KB), and a map is its grid of tiles in the state's 16
  words, a row of pixels at a time into the image's buffer; a mask is
  the same walk writing 255 where the index is, into an A8 image. That
  deleted 26 MB of level PNGs (every land x 16 variants x each palette
  state, plus a mask per cycling entry).
- Each level module's GRID and SCRIPTS moved into a .bin beside it
  (export.level_bin: W*H grid bytes, then the scripts); as Python text
  they were 23 KB a variant. level_module() puts them back as attributes
  on import.
- The 1x atlases (tiles_p*.png, sprites_p*.png) were never loaded by the
  game. TB_MAPS=1 still writes those and the maps, for looking at.

## The walkthrough, checked (2026-09-26)
Marcel Schoen's walkthrough (IGN wiki; v2.1, 2008-15) run against the
port's scripts by tests/walk.py + walkdata.py: each step stands the
bandit on a script's own cell (found by a phrase its code prints --
walk.reach() follows gotos and calls and walks through IFs, since a
script may end inside one branch and go on after it), types the
walkthrough's answers, and reports the text, cubits, artifacts, lives,
invulnerability, level and keys. A couple of ticks run after each load
and step, because a land's tick script sets its stage up (Greymoon's
var 55, the Hermit's lasting tally) and counts what a step did.
- MATCHES: the Zardoz scroll (TEN -> 3D); the King's crown (10000, and
  the artifact kept); Greymoon's Mad Hermit end to end (torch, BLOOD,
  GRAVE-DIRT, DIAMOND -> "won all four", 2000) with the wine/shepherd
  and rubble/grave trades, the chests (pellets, 2500 paper, crystals ->
  diamond) and all five Unicorn answers; Ghost Town's four burials (1500
  at the last), the tar pit word (the script's list is exactly the
  walkthrough's five) and the watch (5000 + artifact); the Sentinel's
  ankh (1000); the Guardian's scroll (RIGHT LEFT RIGHT LEFT with the
  ankh), scepter (1000), Sphinx (YES YES MAN, 5000), DREAMS (1000);
  Cheops' entry (turned back without the scepter; the second time hurt
  and turned back), USE SCEPTER / USE ANKH, the mask (7500 + artifact);
  the Excalibur's four passwords, ring (500), crystals twice (500 the
  second time), crate pin, panel charm, Lt. Moore (the lucky patch only
  at 4D), all three phaser outcomes, the captain (5000 + artifact), the
  999 holes (no right one), and the stages 1A 2B 3C 4D; Gridville's
  treasure teleporter in exactly 1D 2B 2D 3B 3C 4A 4D; SHADOWLAND's
  prize cell (9,9) only at 4D (2500 + the ghost artifact); the ending's
  letter from Bill Dunlevy & Harry Lafnear once vars 9..24 are all
  closed.
- FIXED BY IT: (1) a way out into the SAME land arrived a stage short
  -- $27bc4 bumps the land being left before $25434 loads the next, and
  the port read the target's stage before the bump. Zardoz landed on 3C
  and, worse, the Excalibur's own setup (1B -> set 4, exit into itself)
  landed on 2A instead of 2B. exit_to now bumps the COUNTER (visits, as
  op $12 may have set it), not variant+1, and records completion from
  it too ($27c08). (2) op $13 hurt the one bandit for both players: a
  script hurts both by swapping (op $14) between two of them, and the
  ST's $2a4b0 lands on the current player ($24780) -- player 2 is not
  there in a one-player game. Cheops' second warning is 4 lives, not 8.
- THE WALKTHROUGH IS OFF: Cheops' second warning is 4 hits in the ST's
  code (op $13 [3], n+1 calls), not "five". The Guardian directions are
  RIGHT LEFT RIGHT LEFT (it says "such as LEFT, RIGHT, ..." -- an
  example). The Hermit's first answer in each hand is YES ("ready to
  answer?") and then the item; it abbreviates.
- Learned about the VM on the way: a "PRESS ESCAPE" wait (op 6, length
  0) is answered only by Escape (or fire), and from op 6 that ABORTS the
  script ($275d4 restores the stack saved at $27928) -- a script's later
  "pages" are entry points of their own (script 24 starts right after
  script 23's wait: the security door and Lt. Moore share a cell). A
  text's control codes can hold a 0 (a cursor move to column 0), so read
  a transcript off what is drawn, not up to the first NUL.
- THE END is ported now: see its own section below.

## THE END (level 17), ported 2026-09-28

Reached from the journal once vars 9..24 are all closed (the hub's setup
sets var 43): the page says PRESS ESCAPE instead of offering S/L, Escape
shows the letter from Bill Dunlevy & Harry Lafnear, and Escape again
exits by hub record 0 to LEVEL 17 at 7,10. Watched in Hatari
(`hatari/seq_end.py`: the vars poked, warped onto the sign; Escape is
scancode `'01'` -- a bare `1` is the CHARACTER 1): a bright sky over the
grass, the sun sinking, the sky through red to night, stars fading in,
the moon rising and crossing, and the title about 20 s later.

- It is ALL the level's tick script, in ops the port already had: var
  16 counts ticks (+= var 254, 1); at 96, 99, ..., 126 op $11 steps the
  palette through the sunset; at 129 night, and stars (kinds 133/134,
  op $23 fade-in) at 129, 132, 135, 138, with the moon (kind 4) from
  6,9 and nine kind 9s out along row 0; at 383 op $2B.
- The engine's level-17 cases ($24756 == $11): the view is 20x12 cells
  from unit (0, 8) with no panel ($29858 table $2b804, $28ee6, $2a896);
  the bandit's $4a (no steering) is 20000 ticks; no rank ($2a716), no
  artifact pickup display, no player 2 ($261ee). The port shows 80x45
  units centred, the foot of the grass cut to fit 546 rows at 3x.
- Kind 132 is a HORIZON: a patch of grass at 14,9 in front of the
  setting sun, and another at 6,9 in front of the rising moon. Its type
  speed is 0, and speed 0 moves not at all ($29c8c `beq $29d48` over the
  whole direction switch) -- the port used to make it 1, so the stars
  and horizons wandered; kinds 132-134 are the only ones spawned with 0.
  It also has to draw OVER the sun it hides, so actor sprites are now
  handed out bottom first (a later spawn draws on top).
- Op $2B ($26f4a) sets both players' status to 1; $27e3c counts 20
  ticks of that and ends the game -- in level 17 without the GAME OVER
  text -- to the high scores and the title. The port starts a new game
  at the hub (`new_game`), everything reset. Anywhere else $2B would go
  to the port's game_over.
- The palette: the sunset is 16 palette steps, and a baked atlas set is
  ~8 MB decoded, so level 17 is recoloured LIVE -- the map rebuilt from
  tiles.bin in the current words, and `LiveSprites` paints the frames it
  can show (the bandit, his shots, every kind its script spawns) from
  `sprites.bin` (every frame's indices, 255 = see-through, written by
  export.py) into one atlas, again in place on each step.
- tests/theend.py goes the real way in (gates closed, the journal,
  Escape twice), photographs the moments Hatari did (TB_SHOTS=dir), and
  checks the new game after.

## BANDIT STUDIO (the port's own, not the ST's)

On screen it is BANDIT STUDIO (renamed from THE FACTORY 2026-09-27):
the panel's title is drawn in MAJOR HAZARD's land font (LAND_FONTS[4],
font 4) at HS -- the size the panel draws a level's name --
(`title_image`, yellow over an orange second layer), the played map's
level name is BANDIT STUDIO, and the game's button back to it reads
STUDIO. The CODE still says factory (factory.py, Factory, FACTORY_*,
the tests), and the saved data key stays `factory`: renaming that
would strand every map already built.

A gate the port adds to the Timegates at 4,3, on the upper field two
cells from the start, drawn from `FACTORY_ICON` in main.py (a pixel
string, so no ripped art). Walking onto it opens `game/factory.py`; the
game is paused under it and SAVE & EXIT (or Esc) puts him on 4,4 facing
down. What was built is in the app's saved data under `factory`, beside
the journal (`{"land", "cam", "tiles": [[x, y, tile, land, turns]], "things":
[[x, y, "e"|"i", kind|code, land]]}`). A quit while it is up saves too
(the `closing` hook).

- The map is 64x64 cells, the size of the game's biggest lands, drawn
  at 1x and scaled 3 like the game's; an empty cell is space, one of
  sixteen star cells picked by a hash of its position (fewer and the
  stars line up in columns).
- A piece remembers its LAND, not a palette: tiles are baked into the
  map from tiles.bin with that land's palette words, and enemies/items
  are sprites off that land's atlases. So a Sentinel wall beside a
  Greymoon door each keeps its own colours.
- The lists are per land, read from variant 0 once a session: every
  tile its grid uses, the monster kinds it places or spawns
  (kind >= 42), and keys, locks, treasure plus its overlays.
- Drag from a list onto the map; tap an entry to select it and tap the
  map to stamp it; drag a placed piece to move it and off the map to
  remove it; drag empty space, the arrows or the d-pad to scroll.
- A TAP on a placed tile turns it a quarter turn clockwise -- with
  nothing selected, or with that same tile selected; with anything else
  selected the tap stamps as before (an enemy onto a wall, a new tile
  over an old one). The turn is the tile's fifth field (0..3; a save
  without it reads as 0) and lives only in the PICTURE: the grid keeps
  the tile's code, so what a cell lets you walk on does not change, and
  a cell the game repaints (a shot changing it) comes back unturned.
  Turned rows are built from the flat ones and cached per (tile, turns);
  a carried turned tile's ghost wears `sprite.rot`.
- The d-pad that walked him onto the gate is still held when the
  factory opens: it pans only after it has been let go once.
- PLAY saves and hands the map to load_level as level 99
  (`FACTORY_LEVEL`) through `Factory.level()`, an object with a level
  module's fields: no scripts, exits or spawns, empty space as FLOOR,
  the bandit on the cell in the middle of the editor's view. The map
  picture is the editor's (every tile in its own land's colours) and
  enemies and items carry their land's atlas (ACTOR_ART, ITEM_ART);
  the bandit, shots and changed cells use the land chosen in the
  dropdown. make_actor now sets its sprite's image every time, since a
  pool sprite may come back from a factory enemy in another palette.
  The FACTORY button beside DEBUG, Esc, or a game over goes back to the
  editor; SAVE & EXIT from there goes to the hub. tests/factoryplay.py.
- tests/factorytest.py walks in, builds, moves, removes, pans, saves by
  a tap and walks back in to check it came back (TULIP_HOME a scratch
  drawer: it saves). The test is not called `factory`: that name is the
  game's module, and the tests dir is on the same path.

## Project log (the assistant's running memory of this port)

Brian wants Time Bandit 2.1 (Microdeal/MichTron, Dunlevy & Lafnear) ported to Tulip 2 for fun, private use only: game logic rewritten in Python, sprites/maps ripped from the disk, NO 68000 emulator in tulip (an emulator on the dev Mac for analysis is fine). Hub world first, shooter levels later, text-adventure parts deferred.

Disk facts (from ~/Downloads/time_bandit_2_1_microdeal/*.stx, Pasti):
- Single-sided, 80 tracks x 9 x 512 — effectively a plain .st; the only protection is CRC-error sector 1 on tracks 2 and 3.
- GEMDOS FAT holds only a 693-byte loader (BANDIT.TOS / AUTO/BANDIT.PRG) and TIMELORD.HS (high scores); FAT marks the rest used.
- Phase 0 DONE 2026-09-25: tools/timebandit/extract.py reproduces RAM at $20000 byte-for-byte (verified vs Hatari at first game PC). Layer 1: plain[t]=raw[t]^raw[t+1], tracks 8..79 to $20000. Layer 2: $25372 LCG xor+rol from $6d406 down to [$2536c]=$25406. No packer. Entry $20000 -> jmp $25372; main init at $25406. Code $25000-$31000; $32000-$46000 is BSS/screens; data $48000-$6d400 static.
- tools/timebandit/hatari_drive.py drives Hatari over --control-socket (keys, screenshots, RAM dumps). Pressing '1' on the title goes straight into THE TIMEGATES (hub): split-screen, two ~144x112 viewports, CUBITS counter. brew hatari pulls sdl2-compat which hijacks /opt/homebrew/opt/sdl2 — fixed with `brew unlink sdl2-compat && brew link --overwrite sdl2` (hatari links sdl2-compat by its own path).

- Phase 1 (2026-09-25): tools/timebandit/level.py rebuilds a level's tile grid exactly (bar random variants); tools/timebandit/NOTES.md holds every address found. Brian wants ONE-PLAYER mode: title key ASCII '1' -> $201ba=0 -> single 176x176 view (3x = 528, fits APP_H). Hatari socket `keypress 2` types the CHARACTER '2' (= two-player!); multi-digit = scancode.

- Phase 2/4 start (2026-09-25): tools/timebandit/export.py writes atlases (+ x3 nearest copies — image_scale is bilinear), levelN.py and levelN_x3.png into ~/.local/share/tulipcc2/timebandit/; a playable hub app lives there as main.py (NOT in the repo). Script VM + 3rd decrypt layer decoded (NOTES.md). Brian asked for Hatari snapshots instead of cold boots: use hatari_drive.py --state <title .sav> (scratchpad st/tb_title_kbd.sav, keyboard controller chosen).

- Sentinel ported 2026-09-25: main.py is now a small engine (levels via exported levelN.py, script VM, monsters, items, teleports, exits). Headless test pattern: feed `run("timebandit")` then grab `Timebandit.last` via sys.modules and call load_level/arrived directly. Hatari snapshot st/tb_sentinel.sav sits in the Sentinel.

- All 16 Sentinel variants + text screens ported 2026-09-25: exports levelN_vV.py/png; app has level/variant dropdowns, GO, INVINCIBLE; script VM is a generator (input yields). Hatari: poke $20862+level to pick a variant before entering.

- Cheops' Curse (level 10) ported 2026-09-25: per-tick level script, script-cell cooldown, spawn ops, actor flags (push/hp/bounce). Engine is now generic enough that a new land is mostly: add to exporter levels + PORTED, then check for new ops/tiles.

- The Guardian (level 12) ported 2026-09-25: hunters (trail), straight/follower trains, teleport safety. Ported so far: hub, 13 Sentinel, 10 Cheops, 12 Guardian.

- The Excalibur (level 7) ported 2026-09-25: splitter/shrapnel/shooter flags, despawn after 225 unseen ticks, op $11 palette writes -> exporter bakes one map+atlas set per palette state (script_palette_states) and the app swaps on repaint(). A level var that differs from a Hatari dump may just be a tick clock — read the tick script first.

- Castle Greymoon (level 1) ported 2026-09-25. Hatari shortcut into any hub gate: poke BOTH $20256 (cell x,y) and $2025e (units, x2) to the cell before the gate, then press toward it (seq23). Composite offsets are signed (fixed in level.py). Ported so far: hub, 13, 10, 12, 7, 1, 2, 3, 4, 5 (Shadowland = Pac-Man: dots are tiles eaten in the arrival handler $26e2e; grep the listing with -F or `$` anchors; Major Hazard: enters on a teleport; kinds <24 placed are transient; King's Crown, gate at 10,15; variant poke $20862+level). Repo now lives at ~/outside/tulip2.

**Why:** ripped assets are copyrighted — keep them out of the repo; extraction tools may live in tools/, output goes to the user drawer.
**How to apply:** start from the phased plan (decrypt → RAM dump → palette/sprite/tile rip → map + hub entry → Python game).
