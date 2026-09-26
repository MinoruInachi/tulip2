"""Check a rebuilt level against a Hatari RAM dump -- step 4 of porting
a level (NOTES.md): cells whose WALKABILITY differs (the rest is random
tile variety), the logic words ($80nn items, $A0|k script cells) against
level.py's placements, the live actor kinds, the variables, and the
palette the game is showing.

    python3 tools/timebandit/dumpcheck.py tb_image.bin dump.bin LEVEL VARIANT
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import level  # noqa: E402

ACTORS, ACTOR_SIZE, VARS, LIVE_PAL = 0x233FE, 0x48, 0x20658, 0x24C28


def walkable(t):
    return t >= 0x92 and t != 0xEB


def main():
    image, dump, n, v = sys.argv[1], sys.argv[2], int(sys.argv[3]), \
        int(sys.argv[4])
    img = level.Image(open(image, "rb").read())
    d = open(dump, "rb").read()
    lv = level.Level(img, n, variant=v)
    word = lambda a: struct.unpack_from(">H", d, a)[0]
    bad, logic = [], []
    for y in range(lv.h):
        for x in range(lv.w):
            w = word(0x45AAA + y * 128 + x * 2)
            if w & 0x8000:
                logic.append((x, y, "%04x" % w))
            elif walkable(w & 0xFF) != walkable(lv.grid[y][x] & 0xFF):
                bad.append((x, y, lv.grid[y][x] & 0xFF, w & 0xFF))
    print("%s %s: %d cells differ in walkability %s" % (
        lv.name, lv.label(), len(bad), bad[:12]))
    print("dump logic words:", logic)
    print("level.py: keys %s locks %s treasures %s overlays %s" % (
        lv.keys(), lv.locks(), lv.treasures(), lv.overlays))
    kinds = {}
    for s in range(64):
        a = ACTORS + s * ACTOR_SIZE
        if word(a):
            k = word(a + 0x10)
            kinds[k] = kinds.get(k, 0) + 1
    print("live actor kinds (slot has a cell):", kinds)
    print("level.py actors:", [(x, y, k) for x, y, k, e in lv.actors])
    print("vars:", [(k, struct.unpack_from(">h", d, VARS + 2 * k)[0])
                    for k in range(256)
                    if word(VARS + 2 * k) and k not in (25, 26)])
    print("live palette:", ["%03x" % word(LIVE_PAL + 2 * i)
                            for i in range(16)])
    print("level palette:", ["%x" % w for w in (
        level.setup_palette(img, lv) or img.palette_words(lv.pal))])


if __name__ == "__main__":
    main()
