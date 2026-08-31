"""Label Kenney sprites by LOOKING AT THEM, and write server/kenney_labels.tsv.

    ANTHROPIC_API_KEY=... python3 tools/label_assets.py --match tile_0106
    ANTHROPIC_API_KEY=... python3 tools/label_assets.py --all
    python3 tools/label_assets.py --match tile_0106 --sheets-only

**THE PATH IS NOT ALWAYS THE DESCRIPTION.** The index was built on the
premise that it is — `2d/Generic Items/Colored/genericItem_color_051.png`
reads perfectly well — and for most of the library that holds. It falls
apart exactly where a pack ships a numbered TILE SHEET: `tile_0106.png`
tells you nothing at all, there are thirty-one of them, and one is a
slice of pizza that no search for `pizza` will ever find. 25,565 of the
39,713 sprites in this library have a name of that shape.

So a vision model reads the picture and writes down what it is. The
labels join onto the index BY PATH in a file of their own rather than as
a sixth column, for three reasons: this is a long, resumable, costed run
and a half-finished one has to be usable; `gen_kenney_index.py` can
rebuild the index without knowing this exists; and a label is an OPINION
where every other column is a measurement, which is worth keeping
visibly separate.

**A CONTACT SHEET, NOT ONE CALL PER SPRITE**, and the saving is not
small: a 16x16 sprite costs about as many image tokens as the prompt
asking about it, so 25 sprites in one picture is most of the per-call
overhead divided by 25. What it costs instead is the model's grip on
WHICH CELL IT IS TALKING ABOUT, which is the whole risk of this shape —
hence the index digits drawn into every cell (a grid it has to count is
a grid it will miscount) and the strict `N: label` output, checked
against the cells actually sent. A sheet whose answer does not line up
is retried once and then dropped rather than written crooked.

**THE CHECKERBOARD MATTERS.** Sheet art is mostly transparent, and a
transparent sprite composited onto black loses every dark outline it
has — which for pixel art is most of the drawing. The checks also tell
the model where one cell ends and the next begins.

Resumable: every sprite already in the output is skipped, so an
interrupted run costs the sheet it was on.
"""

import argparse
import base64
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from pnglite import read_png, write_png, downscale       # noqa: E402

# The library moved out of surfer to its own repo (shorepine/kenney);
# a local checkout lives at build/kenney-repo — the same tree the index
# generators read. --lib overrides, which is also how the 3D tile pass
# points at rendered model tiles.
LIB = os.path.join(REPO, "build", "kenney-repo")
INDEX = os.path.join(REPO, "server", "kenney_index.tsv")

# GZIPPED, BECAUSE THIS FILE IS COMMITTED. Full coverage is 39,262 rows
# and measured 19.8 MB of plain text against 3.6 MB gzipped (5.6x — the
# tag lists repeat heavily). Git keeps every version of every blob, so
# the uncompressed one costs 20 MB per commit for as long as the repo
# exists, and rewriting it out of history later is much worse than
# choosing right the first time.
OUT = os.path.join(REPO, "server", "kenney_labels.tsv.gz")

# ...and the PLAIN one is still read, never written. A long run was in
# flight when this changed, and a labeller that stopped seeing 5,000
# already-paid-for labels would relabel every one of them. `--compact`
# folds it in. Anything here is also gitignored, so the 20 MB working
# copy cannot be committed by accident.
OUT_PLAIN = os.path.join(REPO, "server", "kenney_labels.tsv")

MODEL = "claude-haiku-4-5-20251001"
API = "https://api.anthropic.com/v1/messages"
PER_SHEET = 25
COLS = 5
CELL = 104
PAD = 8
MAX_LABEL = 60

PROMPT = """These are %d pieces of pixel art from a game asset library, laid \
out on a grid. Each cell has its index drawn in the top-left corner in \
magenta, and a grey checkerboard behind the art marks the cell's bounds — \
the checkerboard is NOT part of the picture.

For each cell, write what the art actually depicts. Reply with exactly one \
line per cell, in this format and nothing else:

N: short name | comma, separated, search, words

The short name is two or three words a person would call it ("slice of \
pizza", "knight with sword", "grass floor tile"). The search words are what \
someone might type to find it — the object, its parts, its category, its \
setting. Include a synonym or two. Do not mention pixel art, sprites, tiles, \
game assets, transparency or the checkerboard; those are true of everything \
here and are useless for searching.

If a cell is genuinely unreadable or shows no recognisable object, write \
`N: abstract | ` and the colours or shapes you can see. Never skip a number \
and never invent one. Indices %d to %d, in order."""

# A 3x5 digit font. The index is DRAWN rather than described in the prompt
# because "count five across and five down" is a thing a model gets wrong
# about one cell in twenty, and a wrong cell is a label attached to the
# wrong picture — which is worse than no label, because nothing downstream
# can tell.
DIGITS = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
}


def sprites_from_index(match=None, want_all=False):
    """(path, id) for everything to label, in index order."""
    out = []
    with open(INDEX, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 5 or p[0] == "path":
                continue
            # A CONTINUATION FRAME IS NOT A PICTURE TO LABEL. The leader
            # carries the animation and is the only thing search returns,
            # so labelling frames 2..5 is money spent on rows nobody can
            # reach.
            if p[3] == "^":
                continue
            if want_all or (match and match in p[0]):
                out.append((p[0], p[4]))
    return out


HEADER = "path\tid\tlabel\ttags\n"


def _read(path):
    """Rows out of a label file, gzipped or not. Empty if it is not there."""
    if not os.path.isfile(path):
        return
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) >= 3 and p[0] and p[0] != "path":
                yield p


def load_done():
    """path -> row, from BOTH files.

    The plain one first so the gz wins on any path in both — they should
    agree, and if they ever do not, the compacted file is the one that
    was written deliberately.
    """
    done = {}
    for src in (OUT_PLAIN, OUT):
        for p in _read(src):
            done[p[0]] = p
    return done


def compact():
    """Fold everything into ONE gzip member and report.

    Appending during a run writes a member per sheet, which is valid —
    gzip readers concatenate members transparently — and it is what makes
    a crashed run keep its work. But 1,570 tiny members compress far
    worse than one stream, because each starts with an empty dictionary.
    So a finished run is rewritten once, which is a second or two and
    most of the ratio.
    """
    rows = load_done()
    tmp = OUT + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=9) as f:
        f.write(HEADER)
        for path in sorted(rows):
            f.write("\t".join(rows[path][:4]) + "\n")
    os.replace(tmp, OUT)
    n = os.path.getsize(OUT)
    print("compacted %d labels -> %s (%.1f MB)" % (len(rows), OUT, n / 1e6),
          file=sys.stderr)
    if os.path.isfile(OUT_PLAIN):
        print("(%s is folded in and gitignored; delete it when you are "
              "happy)" % OUT_PLAIN, file=sys.stderr)
    return len(rows)


def sheet(batch, first):
    """A contact sheet of `batch` paths -> PNG bytes. `first` is its
    1-based index in the run, which is what gets drawn in each cell."""
    rows = (len(batch) + COLS - 1) // COLS
    W, H = COLS * CELL, rows * CELL
    buf = bytearray(b"\x00\x00\x00\xff" * (W * H))

    def px(x, y, r, g, b):
        if 0 <= x < W and 0 <= y < H:
            i = (y * W + x) * 4
            buf[i:i + 4] = bytes((r, g, b, 255))

    def under(x, y):
        """What is already at (x, y), or None if that is off the sheet.

        The alpha blend below needs to READ the buffer, and reading is
        where the bounds check was missing — px() guarded the write, so
        an out-of-range pixel raised on the read one line earlier. Both
        halves of a blend need the same guard.
        """
        if 0 <= x < W and 0 <= y < H:
            j = (y * W + x) * 4
            return buf[j], buf[j + 1], buf[j + 2]
        return None

    for n, rel in enumerate(batch):
        cx, cy = (n % COLS) * CELL, (n // COLS) * CELL
        inner = CELL - 2 * PAD
        for yy in range(inner):
            for xx in range(inner):
                c = 100 if ((xx // 8) + (yy // 8)) % 2 else 136
                px(cx + PAD + xx, cy + PAD + yy, c, c, c)
        try:
            w, h, rgba = read_png(os.path.join(LIB, rel))
        except Exception as e:                  # noqa: BLE001
            print("  ! %s: %s" % (rel, e), file=sys.stderr)
            continue
        # A CELL IS A CEILING, and 44% of this library is over it — up
        # to 2048px against an 88px cell. Anything bigger is downscaled
        # to fit BEFORE it is drawn.
        #
        # Without this the sprite was blitted at its own size into a cell
        # a twentieth as wide, which does not merely look wrong: it draws
        # over its neighbours, so a sheet with one background tile on it
        # labels every sprite after it from a picture nobody can see. The
        # crash (an index off the end of the last row) was the lucky half
        # of that bug — the silent half is a smeared sheet that answers
        # confidently.
        if max(w, h) > inner:
            f = inner / float(max(w, h))
            dw, dh = max(1, int(w * f)), max(1, int(h * f))
            rgba = downscale(rgba, w, h, dw, dh)
            w, h = dw, dh
        # NEAREST NEIGHBOUR AND AN INTEGER FACTOR going UP. A smoothed or
        # fractional upscale of 16x16 art turns every edge into a
        # gradient, which is precisely the information the model is being
        # asked to read. (Coming DOWN is the opposite: a box filter keeps
        # a thin feature that nearest-neighbour would drop entirely.)
        scale = max(1, inner // max(w, h))
        ox, oy = cx + (CELL - w * scale) // 2, cy + (CELL - h * scale) // 2
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 4
                r, g, b, a = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
                if a < 8:
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        X, Y = ox + x * scale + dx, oy + y * scale + dy
                        if a == 255:
                            px(X, Y, r, g, b)
                            continue
                        bg = under(X, Y)
                        if bg is None:
                            continue
                        f = a / 255.0
                        px(X, Y,
                           int(r * f + bg[0] * (1 - f)),
                           int(g * f + bg[1] * (1 - f)),
                           int(b * f + bg[2] * (1 - f)))
        # ...and the index, over the top, in a colour no Kenney sprite
        # uses so it cannot be read as part of the art.
        label, dx0 = str(first + n), 0
        for ch in label:
            rows5 = DIGITS.get(ch)
            if not rows5:
                continue
            for ry, bits in enumerate(rows5):
                for rx, bit in enumerate(bits):
                    if bit == "1":
                        for sy in range(2):
                            for sx in range(2):
                                px(cx + 2 + (dx0 + rx) * 2 + sx,
                                   cy + 2 + ry * 2 + sy, 255, 0, 255)
            dx0 += 4
    return write_png(W, H, bytes(buf))


_LINE = re.compile(r"^\s*(\d+)\s*[:.]\s*(.*)$")


def parse(text, first, count):
    """-> {index: (name, tags)} for indices in range only."""
    out = {}
    for line in (text or "").splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        n = int(m.group(1))
        if not (first <= n < first + count):
            continue
        body = m.group(2).strip()
        name, _, tags = body.partition("|")
        name = name.strip().strip(".").lower()[:MAX_LABEL]
        tags = re.sub(r"\s*,\s*", ",", tags.strip().lower()).strip(",")
        if name:
            out[n] = (name, tags[:160])
    return out


def call(key, png, first, count, tries=3):
    body = {
        "model": MODEL,
        "max_tokens": 2000,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/png",
                    "data": base64.b64encode(png).decode("ascii")}},
                {"type": "text",
                 "text": PROMPT % (count, first, first + count - 1)},
            ],
        }],
    }
    req = urllib.request.Request(
        API, data=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json",
                 "anthropic-version": "2023-06-01",
                 "x-api-key": key})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.loads(r.read())
            return "".join(b.get("text", "") for b in d.get("content", []))
        except urllib.error.HTTPError as e:
            # 429 and 5xx are worth waiting out; a 400 is a bug in this
            # file and retrying it just spends the same money twice.
            if e.code not in (429, 500, 502, 503, 529) or attempt == tries - 1:
                raise
            wait = 2 ** attempt * 5
            print("  http %d, retrying in %ds" % (e.code, wait),
                  file=sys.stderr)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt * 5)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match", help="substring of the path to label")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sheets-only", action="store_true",
                    help="write the contact sheets to /tmp and stop — no "
                         "API call, no key needed. What to look at when a "
                         "batch comes back nonsense.")
    ap.add_argument("--sheet-dir", default="/tmp/tulip_label_sheets")
    ap.add_argument("--compact", action="store_true",
                    help="fold every label file into one gzip stream and "
                         "stop. Run this after a run finishes, before "
                         "committing.")
    ap.add_argument("--lib", help="root the sprite paths resolve under "
                                  "(default: build/kenney-repo)")
    ap.add_argument("--index", help="worklist tsv (default: the sprite "
                                    "index). The 3D pass hands a tiny "
                                    "index of rendered model tiles here.")
    ap.add_argument("--models", action="store_true",
                    help="the pictures are RENDERS OF 3D MODELS, not "
                         "pixel art — reword the prompt so the answers "
                         "describe the object, not the render")
    a = ap.parse_args()
    global LIB, INDEX, PROMPT
    if a.lib:
        LIB = a.lib
    if a.index:
        INDEX = a.index
    if a.models:
        PROMPT = PROMPT.replace(
            "pieces of pixel art from a game asset library",
            "renders of low-poly 3D game models from an asset library")
    if a.compact:
        compact()
        return
    if not a.match and not a.all:
        ap.error("give --match or --all")

    want = sprites_from_index(a.match, a.all)
    done = load_done()
    todo = [(p, i) for p, i in want if p not in done]
    if a.limit:
        todo = todo[:a.limit]
    print("%d sprites, %d already labelled, %d to do"
          % (len(want), len(want) - len(todo), len(todo)), file=sys.stderr)
    if not todo:
        return

    key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("CLAUDE_API_KEY")
    if not key and not a.sheets_only:
        sys.exit("set ANTHROPIC_API_KEY (or run with --sheets-only)")
    if a.sheets_only:
        os.makedirs(a.sheet_dir, exist_ok=True)

    fresh, missed = 0, 0
    for start in range(0, len(todo), PER_SHEET):
        batch = todo[start:start + PER_SHEET]
        first = start + 1
        png = sheet([p for p, _i in batch], first)
        if a.sheets_only:
            fn = os.path.join(a.sheet_dir, "sheet_%05d.png" % first)
            with open(fn, "wb") as f:
                f.write(png)
            for n, (p, i) in enumerate(batch):
                print("%d\t%s\t%s" % (first + n, i, p))
            print("-> %s" % fn, file=sys.stderr)
            continue

        got = parse(call(key, png, first, len(batch)), first, len(batch))
        # ONE RETRY, and only for the cells that did not come back. A
        # sheet that half-answered is the failure mode this shape has;
        # writing the half and moving on would leave holes nobody can
        # find later, and re-sending the whole sheet is cheap.
        if len(got) < len(batch):
            got2 = parse(call(key, png, first, len(batch)), first, len(batch))
            if len(got2) > len(got):
                got = got2
        # ONE MEMBER PER SHEET, appended. A gzip file is allowed to be
        # several members back to back and every reader joins them, so
        # this keeps a crashed run's work exactly the way appending to a
        # plain file did. compact() below rewrites it as one stream.
        first_write = not os.path.isfile(OUT)
        with gzip.open(OUT, "at", encoding="utf-8", compresslevel=9) as f:
            if first_write:
                f.write(HEADER)
            for n, (p, i) in enumerate(batch):
                nm = got.get(first + n)
                if not nm:
                    missed += 1
                    continue
                f.write("%s\t%s\t%s\t%s\n" % (p, i, nm[0], nm[1]))
                fresh += 1
        print("  %d/%d labelled%s"
              % (fresh, len(todo),
                 "  (%d unanswered)" % missed if missed else ""),
              file=sys.stderr, flush=True)

    print("wrote %d labels to %s%s"
          % (fresh, OUT, ", %d cells unanswered" % missed if missed else ""),
          file=sys.stderr)
    # A FINISHED RUN COMPACTS ITSELF, so the committed file is one stream
    # whether or not anybody remembers the flag.
    if fresh:
        compact()


if __name__ == "__main__":
    main()
