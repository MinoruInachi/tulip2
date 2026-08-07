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
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pnglite                                          # noqa: E402
import assetid                                          # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(HERE, "surfer", "assets", "kenney", "lib")
OUT = os.path.join(HERE, "server", "kenney_index.tsv")
OUT_ANIM = os.path.join(HERE, "server", "kenney_anim.tsv")

ALPHA_MIN = 128          # below this a pixel is not part of the picture
SAMPLE_MAX = 4096        # pixels looked at per sprite; big art is subsampled

# ---------------------------------------------------------------------
# ANIMATIONS: which numbered files are frames of one thing
#
# 63.9% of the library sits in a group of files that share a stem and end
# in a number, and almost none of those are animations: the biggest is
# 1,036 map tiles, and the commonest shape by far is an isometric prop in
# its FOUR ROTATIONS (997 such groups). So the number is not the signal.
#
# The signal is an ACTION WORD in the stem, matched as a whole token.
# Measured against contact sheets of random groups: 13 of 14 correct, and
# of 137 non-matching groups inside packs that do contain animation, one
# was a real miss. It finds 177 animations over 628 files.
#
# TOKENISE, never substring. The first pass matched `walk` inside
# sideWALK, `run` inside tRUNk and `die` inside meDIEval, and all three
# arrived as animations. `die` is gone from the vocabulary altogether for
# a second reason: it is a homonym, and Boardgame Pack's `dieRed_border`
# is six faces of a DICE.
#
# The other thing that does NOT work, so nobody re-tries it: clustering
# by pixel similarity. Frames of a walk cycle are deliberately different
# pictures (measured mean difference 16.2) while four rotations of a tile
# are nearly identical (12.3) — so similarity finds near-duplicates,
# which is the opposite question.
ACTIONS = {
    "walk", "walking", "run", "running", "jump", "jumping", "climb",
    "climbing", "swim", "swimming", "fly", "flying", "float", "floating",
    "attack", "attacking", "hit", "hurt", "duck", "crouch", "fall",
    "falling", "roll", "rolling", "slide", "sliding", "kick", "punch",
    "shoot", "shooting", "talk", "talking", "cheer", "blink", "wave",
    "spin", "spinning", "idle", "explosion", "explode", "swing", "throw",
    "push", "pull", "crawl", "dash", "hang", "land", "skid", "swipe",
    "bite", "shine", "burn", "flame", "smoke", "splash", "bubble",
    "spark", "sparkle", "step", "stomp", "wag", "blast",
}
# An animation nobody would sit through, or one big enough to be a tile
# sheet that happens to be named for an action, is not one.
ANIM_MAX_FRAMES = 24

_NUM = re.compile(r"^(.*?)[_\-]?(\d+)$")


def tokens(stem):
    """A stem's WORDS: split on separators and on camelCase humps."""
    out = []
    for part in re.split(r"[_\-\s.]+", stem):
        out += [t.lower() for t in
                re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|[a-z]+|\d+", part)]
    return [t for t in out if t]


def action_of(stem):
    for t in reversed(tokens(stem)):
        if t in ACTIONS:
            return t
    return None


def animations(paths):
    """-> {leader path: (action, [frame paths in order])}

    A group is one directory, one stem, and a trailing number; the frames
    are ordered by that number, and the LEADER is the lowest — which is
    the file a search will return and the name the strip takes.
    """
    groups = {}
    for p in paths:
        d, base = p.rsplit("/", 1) if "/" in p else ("", p)
        m = _NUM.match(base[:-4] if base.endswith(".png") else base)
        if not m:
            continue
        groups.setdefault((d, m.group(1)), []).append((int(m.group(2)), p))
    out = {}
    for (_d, stem), v in groups.items():
        if not 2 <= len(v) <= ANIM_MAX_FRAMES:
            continue
        act = action_of(stem)
        if not act:
            continue
        v.sort()
        out[v[0][1]] = (act, [p for _n, p in v])
    return out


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


def load_ids():
    """path -> id, from whatever the index already has.

    An ID that has been handed out is FINAL. It is what somebody wrote in
    a note and what friend was told to use, so a rebuild must never
    renumber one — see tools/assetid.py. This is why the generator reads
    its own output before writing it, the same way it does for colour.
    """
    out = {}
    try:
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                # ...AND ONLY IF IT IS STILL A LEGAL ID. An id the
                # current rule cannot READ is not an id — it is a string
                # that will never resolve — so it is re-minted rather
                # than preserved. That is what re-issued the 9,657
                # all-letter codes the first cut of code_for produced,
                # and it is how any future tightening reaches the rows
                # that need it without a migration of its own.
                if (len(p) >= 5 and p[0] and p[4]
                        and assetid.looks_like_id(p[4])):
                    out[p[0]] = p[4]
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
            rows.append([path, size, col])

    # ANIMATIONS: a fourth column so a search can COLLAPSE a group into
    # one result. The leader carries its frame count and every following
    # frame carries "^", which find() drops -- a walk cycle is one thing
    # you can pick up, not five things cluttering a page of results.
    anims = animations([r[0] for r in rows])
    follow = set()
    for lead, (_act, frames) in anims.items():
        follow.update(frames[1:])
    for r in rows:
        lead = anims.get(r[0])
        r.append(str(len(lead[1])) if lead else ("^" if r[0] in follow else ""))

    # ...and a fifth: the CANONICAL ID, which is the only column here a
    # person ever types. Kept across rebuilds (load_ids), so this only
    # ever names sprites that are new.
    kept = load_ids()
    ids = assetid.assign([r[0] for r in rows], kept)
    for r in rows:
        r.append(ids[r[0]])
    print("%d ids: %d kept, %d new"
          % (len(rows), sum(1 for r in rows if r[0] in kept),
             sum(1 for r in rows if r[0] not in kept)), file=sys.stderr)

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("path\tsize\tcolor\tanim\tid\n")
        f.write("\n".join("\t".join(r) for r in rows))
        f.write("\n")

    # ...and the frame LIST, in its own file rather than re-derived from
    # the paths at serve time. Two implementations of "which files are
    # one animation" is exactly the drift this repo has been bitten by
    # before; one generator writing both cannot disagree with itself.
    with open(OUT_ANIM, "w", encoding="utf-8") as f:
        f.write("leader\taction\tframes\n")
        for lead in sorted(anims):
            act, frames = anims[lead]
            f.write("%s\t%s\t%s\n" % (lead, act, "\t".join(frames)))
    print("%d animations over %d frames -> %s"
          % (len(anims), sum(len(v[1]) for v in anims.values()), OUT_ANIM),
          file=sys.stderr)
    tally = {}
    for r in rows:
        c = r[2]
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
