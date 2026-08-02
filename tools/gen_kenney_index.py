"""Build server/kenney_index.tsv: path, size, and DOMINANT COLOUR.

    python3 tools/gen_kenney_index.py [surfer/assets/kenney/lib]

The first two columns are a `cut` of surfer's own index. The third is
this file's reason to exist: a colour word per sprite, so `green grass
maxw=32` is a search somebody can type. Without it the only thing to
match on is the path, and Kenney names files `genericItem_color_051.png`.

CACHED, BECAUSE IT IS THREE MINUTES. Decoding 39,713 PNGs in pure Python
takes ~4.7 ms each; every path whose colour is already in the existing
index keeps it, so a rebuild after new art costs only the new art. Delete
the file to force the lot.

WHY THE MODE AND NOT THE MEAN. Averaging a red-and-green sprite gives
brown, which is a colour that is not in it. So every opaque pixel is
named, the names are counted, and the winner is the name most of the
sprite actually is. Transparent pixels are skipped entirely — sheet art
is mostly transparent, and including it would make everything "black".

The vocabulary is deliberately SMALL — twelve words somebody would
actually type. A hundred shades of blue-grey is a worse search than one
`blue`, because the person searching does not know which shade the
designer picked.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pnglite                                          # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(HERE, "surfer", "assets", "kenney", "lib")
OUT = os.path.join(HERE, "server", "kenney_index.tsv")

ALPHA_MIN = 128          # below this a pixel is not part of the picture
SAMPLE_MAX = 4096        # pixels looked at per sprite; big art is subsampled


def rgb_name(r, g, b):
    """One of twelve words. HSV, because hue is what people name."""
    mx, mn = max(r, g, b), min(r, g, b)
    v = mx / 255.0
    s = 0.0 if mx == 0 else (mx - mn) / float(mx)
    if v < 0.16:
        return "black"
    if s < 0.14:
        return "white" if v > 0.72 else "grey"
    d = float(mx - mn)
    if mx == r:
        h = 60.0 * (((g - b) / d) % 6)
    elif mx == g:
        h = 60.0 * (((b - r) / d) + 2)
    else:
        h = 60.0 * (((r - g) / d) + 4)
    if h < 15 or h >= 345:
        return "red"
    if h < 45:
        # BROWN IS DARK ORANGE, and it has to be its own word: half of
        # Kenney's terrain, crates and trees land here, and "orange" for
        # a wooden crate is a search that finds nothing anyone wanted.
        return "brown" if v < 0.62 or (s > 0.55 and v < 0.80) else "orange"
    if h < 70:
        return "yellow"
    if h < 165:
        return "green"
    if h < 195:
        return "cyan"
    if h < 255:
        return "blue"
    if h < 290:
        return "purple"
    return "pink"


def dominant(path):
    """-> (colour word, why). The word is "" for a sprite with no colour,
    and `why` tells the two cases apart: a PNG this decoder cannot read
    is a bug to look at, while a fully TRANSPARENT tile has no dominant
    colour by construction and is completely fine. Reporting them as one
    number called "unreadable" was wrong and made 387 blank tiles look
    like 387 broken files."""
    try:
        w, h, rgba = pnglite.read_png(path)
    except Exception:                                   # noqa: BLE001
        return "", "unreadable"
    n = w * h
    if n <= 0:
        return "", "empty"
    step = 1 if n <= SAMPLE_MAX else n // SAMPLE_MAX
    counts = {}
    for i in range(0, n, step):
        o = i * 4
        if rgba[o + 3] < ALPHA_MIN:
            continue
        k = rgb_name(rgba[o], rgba[o + 1], rgba[o + 2])
        counts[k] = counts.get(k, 0) + 1
    if not counts:
        return "", "transparent"
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0], "ok"


def load_cache():
    """path -> colour, from whatever the index already has."""
    out = {}
    try:
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) >= 3 and p[0] and p[2]:
                    out[p[0]] = p[2]
    except OSError:
        pass
    return out


def main():
    lib = sys.argv[1] if len(sys.argv) > 1 else LIB
    src = os.path.join(lib, "index.tsv")
    cache = load_cache()
    rows, fresh, cached = [], 0, 0
    why_tally = {}
    with open(src, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 3 or not p[0] or p[0] == "path":
                continue
            path, size = p[0], p[2]
            col = cache.get(path)
            if col is None:
                col, why = dominant(os.path.join(lib, path))
                fresh += 1
                if not col:
                    why_tally[why] = why_tally.get(why, 0) + 1
                if fresh % 2000 == 0:
                    print("  ...%d decoded" % fresh, file=sys.stderr,
                          flush=True)
            else:
                cached += 1
            rows.append("%s\t%s\t%s" % (path, size, col))
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("path\tsize\tcolor\n")
        f.write("\n".join(rows))
        f.write("\n")
    tally = {}
    for r in rows:
        c = r.split("\t")[2]
        tally[c or "(none)"] = tally.get(c or "(none)", 0) + 1
    print("%d sprites: %d decoded, %d cached%s"
          % (len(rows), fresh, cached,
             "".join(", %d %s" % (v, k)
                     for k, v in sorted(why_tally.items()))),
          file=sys.stderr)
    for k, v in sorted(tally.items(), key=lambda kv: -kv[1]):
        print("  %-8s %5d" % (k, v), file=sys.stderr)


if __name__ == "__main__":
    main()
