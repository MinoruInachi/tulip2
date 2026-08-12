"""Headless test of the animated-asset format — `make test-anim`.

An animated sprite is ONE PNG: the frames left to right on a common
canvas, with `frames=N fps=... anchor=...` in a standard tEXt chunk. The
things worth testing are the ones that make it a FORMAT rather than a
convention:

  * an ordinary PNG must read as "not an animation", not as a broken one
  * a tagged PNG must still decode as an image in every tool that does
    not know about the chunk — which is the entire argument for this
    container over a bespoke one
  * the frame size is DERIVED from the image and the frame count, never
    stored, because a declared frame width that disagreed with the
    pixels would draw garbage with no way to tell which was right
  * re-tagging REPLACES. An editor that saves twice would otherwise
    leave two chunks and the reader takes the first — the stale one.
  * the alignment arithmetic, which is the whole reason the format
    exists: frames are trimmed to their ink and come in different sizes,
    and where they sit in the cell is decided once, here.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

import anim
import ui

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + str(detail)))


# ---- a strip built the way an app would build one
FW, FH, N = 24, 16, 5
img = surfer.image_new(FW * N, FH, 1)
COLS = []
for i in range(N):
    c = surfer.rgb(20 + i * 45, 80, 220 - i * 40)
    COLS.append(c)
    img.fill(c, i * FW, 0, FW, FH)
png = surfer.write_png(img)

check("a plain PNG is not an animation", anim.info(png) is None)

tagged = anim.tag(png, {"frames": N, "fps": 12, "loop": 1,
                        "anchor": "bottom"})
info = anim.info(tagged)
check("a tagged PNG is", info is not None)
check("...and reports its frame count", info and info["frames"] == N,
      info and info["frames"])
check("...with the frame size DERIVED, not stored",
      info and info["fw"] == FW and info["fh"] == FH,
      info and (info["fw"], info["fh"]))
check("...and the defaults it was given", info and info["fps"] == 12
      and info["anchor"] == "bottom")

# THE WHOLE ARGUMENT FOR THIS CONTAINER: a decoder that knows nothing
# about the chunk still reads the picture.
back = surfer.image(tagged)
check("a tool that ignores the chunk still decodes it",
      back.w == FW * N and back.h == FH, (back.w, back.h))

f = surfer.filmstrip(back, info["fw"], info["fh"], 0, 0)
ui.apps()[0].group.add(f)
check("surfer's filmstrip takes the format as-is", f.w == FW and f.h == FH,
      (f.w, f.h))

# ...and the frames are where the format says they are
surfer.tick()


def fb(x, y):
    b = surfer.fb_read(x, y, 1, 1)
    return b[0], b[1], b[2]


def as888(c):
    return (((c >> 11) & 31) << 3, ((c >> 5) & 63) << 2, (c & 31) << 3)


bad = []
for i in range(N):
    f.frame = i
    surfer.tick()
    got, want = fb(FW // 2, FH // 2), as888(COLS[i])
    if max(abs(got[j] - want[j]) for j in range(3)) > 8:
        bad.append((i, got, want))
check("every frame index draws its own cel", not bad, bad[:2])

# ---- re-tagging replaces rather than appends
t2 = anim.tag(tagged, {"frames": N, "fps": 4})
check("re-tagging REPLACES the chunk", anim.info(t2)["fps"] == 4,
      anim.info(t2)["fps"])
check("...and does not grow the file each time", len(t2) <= len(tagged) + 8,
      (len(tagged), len(t2)))
check("untag makes it an ordinary sprite again",
      anim.info(anim.untag(t2)) is None)
check("...which still decodes", surfer.image(anim.untag(t2)).w == FW * N)

# ---- unknown keys survive, so a newer tool's file is not damaged here
t3 = anim.tag(png, {"frames": 2, "pingpong": 1, "author": "somebody"})
i3 = anim.info(t3)
check("a key this version does not know is kept",
      i3.get("pingpong") == 1 and i3.get("author") == "somebody", i3)

# ---- the alignment arithmetic
KEN = [(39, 48), (39, 45), (39, 45), (49, 42), (64, 38)]   # playerRed_walk
cw, ch, at = anim.place(KEN, "bottom")
check("the cell is the biggest frame", (cw, ch) == (64, 48), (cw, ch))
check("bottom-anchored frames all sit on the floor",
      all(dy + h == ch for (_w, h), (_dx, dy) in zip(KEN, at)), at)
check("...and are centred across", at[0][0] == (64 - 39) // 2, at[0])
cw2, ch2, at2 = anim.place(KEN, "center")
check("centre-anchored frames are centred both ways",
      at2[0] == ((64 - 39) // 2, (48 - 48) // 2), at2[0])
check("topleft leaves them where they were drawn",
      anim.place(KEN, "topleft")[2][3] == (0, 0))
check("no frames is not a crash", anim.place([]) == (0, 0, []))

# ---- the anchor guess
check("a character keeps its feet down", anim.anchor_for("walk") == "bottom")
check("an effect grows about the middle",
      anim.anchor_for("explosion") == "center"
      and anim.anchor_for("smoke") == "center")

# ---- junk in, None out (a listing asks this about every file it sees)
check("a non-PNG is not an animation", anim.info(b"not a png at all") is None)
check("a truncated PNG is not either", anim.info(png[:20]) is None)

# ---- the Hitboxes chunk, the Animation chunk's sibling
boxed = anim.tag_hitboxes(png, [(0, 8, 8, 8), (-16, 8, 40, 8)])
check("hitboxes round-trip, negative offsets included",
      anim.hitboxes(boxed) == [(0, 8, 8, 8), (-16, 8, 40, 8)],
      anim.hitboxes(boxed))
check("a plain picture has none", anim.hitboxes(png) == [])
retag = anim.tag_hitboxes(boxed, [(1, 2, 3, 4)])
check("retagging replaces, never appends",
      anim.hitboxes(retag) == [(1, 2, 3, 4)])
bare = anim.tag_hitboxes(boxed, [])
check("an empty list removes the chunk outright",
      anim.hitboxes(bare) == [] and len(bare) < len(boxed))
both = anim.tag(boxed, {"frames": 2, "fps": 10})
check("Hitboxes and Animation coexist",
      anim.hitboxes(both) == [(0, 8, 8, 8), (-16, 8, 40, 8)]
      and anim.info(both) is not None)
check("a zero-size box is dropped on read",
      anim.hitboxes(anim.tag_hitboxes(png, [(0, 0, 0, 8), (1, 1, 2, 2)]))
      == [(1, 1, 2, 2)])

print()
if fails:
    print("FAIL: %d — %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("OK → an animated sprite is one PNG, and every tool still reads it")
