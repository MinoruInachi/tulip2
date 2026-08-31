"""Kenney art for generated apps: searched here, baked here, shipped back.

**A GENERATED APP CANNOT ASK FOR ART THAT DOES NOT EXIST**, and that is
a property of this file rather than of the prompt. The model searches an
INDEX of the real library and names paths out of it; anything it names
that is not in the index is refused before a byte is fetched. There is
no path by which "a spaceship called cool_ship.png" becomes a file.

WHY THE SERVER AND NOT THE DEVICE. The library is ~250 MB across
53,004 files (48,192 images and 4,812 glTF models), and the index alone
is megabytes. The device's whole user filesystem is 6 MiB, the web
build is one wasm anyone has to download, and megabytes of paths is
more than any prompt should carry. So: a trimmed
index lives here (paths and sizes, ~2 MB, and the path IS the
description — `2d/Generic Items/Colored/genericItem_color_051.png`
reads perfectly well to a model), the bytes are fetched on demand, and
what goes back to the machine is only the handful of pictures the app
actually uses.

FETCHED, NOT VENDORED. The library has a public repo of its own now
(shorepine/kenney — the FULL kenney.nl dump, replacing the culled copy
that used to live inside surfer), so the bytes come from
raw.githubusercontent at bake time and are cached on disk. That keeps
the deploy small — 250 MB of art in a Railway image to serve a 40 KB
app would be absurd — at the cost of a network call the first time a
given file is used. A pinned COMMIT rather than a branch, so the same
request always bakes the same picture.

WHAT COMES BACK is a Python module, which is what every other baked
asset in this repo is (`space_assets.py`, `card_assets.py`,
`taskbar_assets.py`): PNG bytes as literals, handed straight to
`surfer.image()`. Downscaled to the size the app asked for, because the
compositor's rule is bake at final size — a sprite scaled at runtime
costs a transformed blit forever.
"""

from __future__ import annotations

import gzip
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

# tools/pnglite.py is this repo's stdlib PNG codec — the same one the app
# icons are baked with. Imported rather than copied so a fix reaches both.
sys.path.insert(0, str(REPO / "tools"))
from pnglite import (decode_png, downscale, trim, fit,   # noqa: E402
                     write_png)
# ...and the CANONICAL ID, from the same place the generator gets it.
# Two implementations of "what is this sprite called" is how an ID stops
# meaning one picture.
import assetid                                           # noqa: E402
# ...and the GLB SURGERY, shared with tools/gen_lowpoly.py: the stripped
# shape this serves and the shape the demo app freezes must be one
# implementation or they stop being one format.
import glbtools                                          # noqa: E402
# ...and the ANIMATION FORMAT, from python/, for the same reason: the
# device reads and writes the same filmstrips this bakes, and two
# implementations of one file format is how they stop being one format.
sys.path.insert(0, str(REPO / "python"))
import anim                                              # noqa: E402

INDEX = HERE / "kenney_index.tsv"
ANIM = HERE / "kenney_anim.tsv"
CACHE = Path(os.getenv("FRIEND_ASSET_CACHE", "/tmp/tulip_friend_assets"))

# THE LIBRARY HAS ITS OWN REPO NOW — shorepine/kenney, the FULL Kenney
# dump (48,192 images, 4,812 glTF models across 49 kits), built by that
# repo's tools/build_tree.py. It replaced a culled copy vendored inside
# surfer (39,713 sprites under a 20 KB ceiling, and no 3D at all); the
# path scheme is identical for every file the old copy had, which is
# what carried all the ids and vision labels across unchanged.
#
# PINNED TO A COMMIT, not a branch — actually pinned now, where the old
# default was `main` with a comment wishing otherwise: the same request
# has to bake the same picture next month, and a library repo that
# reorganizes must not silently change what an app that named a path
# gets back. Bump the SHA deliberately, with the index regenerated in
# the same commit.
KENNEY_REF = os.getenv("FRIEND_KENNEY_REF",
                       "3694c6879e487c108f55677be7dd2ca75b07cc3b")
RAW = ("https://raw.githubusercontent.com/shorepine/kenney/%s/"
       % KENNEY_REF)

MAX_HITS = 40
MAX_ASSETS = 12          # per app: this is a small-app generator
MAX_SIZE = 256           # px; a sprite bigger than this is a background
DEFAULT_SIZE = 48
FETCH_TIMEOUT = 20

# (path, "WxH", colour). The colour is "" for a fully transparent tile
# and for the handful this decoder cannot read — both are still findable
# by path, they just do not answer a colour word.
_index: list[tuple[str, str, str]] | None = None


def _load() -> list[tuple[str, str, str, str, str]]:
    """(path, size, colour, anim, id) per sprite.

    `anim` is "" for an ordinary sprite, a FRAME COUNT on the first frame
    of an animation, and "^" on every following frame — which find()
    drops, so a five-frame walk cycle is one search result and not five.

    `id` is the CANONICAL NAME — five characters, unique across the whole
    library, and the only column here anybody types. See tools/assetid.py
    for why the file name is not one.
    """
    global _index
    if _index is None:
        rows = []
        if INDEX.is_file():
            with INDEX.open(encoding="utf-8") as f:
                for line in f:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) >= 2 and parts[0] and parts[0] != "path":
                        while len(parts) < 5:
                            parts.append("")
                        rows.append((parts[0], parts[1], parts[2],
                                     parts[3], parts[4]))
        _index = rows
    return _index


_by_id: dict[str, str] | None = None
_id_of: dict[str, str] | None = None


def _id_maps() -> tuple[dict, dict]:
    global _by_id, _id_of
    if _by_id is None:
        _by_id = {i: p for p, _wh, _c, _a, i in _load() if i}
        _id_of = {p: i for p, _wh, _c, _a, i in _load() if i}
    return _by_id, _id_of


def id_path(code: str) -> str | None:
    """The one path this ID names, or None. The whole point of the column."""
    return _id_maps()[0].get(assetid.normalise(code))


def path_id(path: str) -> str:
    return _id_maps()[1].get(path, "")


# ---------------------------------------------------------------- labels
#
# WHAT THE PICTURE IS, as against what the path says it is. The index was
# built on "the path IS the description", which holds right up to a
# numbered tile sheet: `tile_0106.png` describes nothing, there are 31 of
# them, and one is a slice of pizza that no search for `pizza` could ever
# reach. tools/label_assets.py reads them with a vision model and writes
# this file.
#
# ITS OWN FILE, joined by path, for three reasons: the run is long and
# costed and a HALF-FINISHED one has to be usable, `gen_kenney_index.py`
# should be able to rebuild the index without knowing this exists, and a
# label is an OPINION where every other column is a measurement.
#
# MISSING IS THE NORMAL CASE, so nothing may require it: a sprite with no
# label searches exactly as it did before.
#
# GZIPPED, because this file is COMMITTED and shipped in the deploy
# image: 39,262 labels is 19.8 MB of text against 3.6 MB gzipped, and git
# keeps every version of every blob for ever. The plain one is read too
# but never written — it is the labeller's working copy, gitignored, and
# `label_assets.py --compact` is what turns it into the shipped file.
LABELS = HERE / "kenney_labels.tsv.gz"
LABELS_PLAIN = HERE / "kenney_labels.tsv"

_labels: dict[str, str] | None = None


def _label_rows():
    """Rows out of both label files, gzipped or not."""
    for src in (LABELS_PLAIN, LABELS):
        if not src.is_file():
            continue
        if src.suffix == ".gz":
            f = gzip.open(src, "rt", encoding="utf-8")
        else:
            f = src.open(encoding="utf-8")
        with f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) >= 3 and p[0] and p[0] != "path":
                    yield p


def labels() -> dict:
    """path -> one lower-case blob of label + tags, ready to substring."""
    global _labels
    if _labels is None:
        out = {}
        for p in _label_rows():
            tags = p[3].replace(",", " ") if len(p) > 3 else ""
            out[p[0]] = ("%s %s" % (p[2], tags)).lower()
        _labels = out
    return _labels


_anim: dict | None = None


def anim_groups() -> dict:
    """leader path -> (action, [frame paths in order]).

    Its own file rather than re-derived from the paths at serve time:
    two implementations of "which files are one animation" is exactly the
    drift this repo has been bitten by before, and one generator writes
    both this and the index column.
    """
    global _anim
    if _anim is None:
        out = {}
        if ANIM.is_file():
            with ANIM.open(encoding="utf-8") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 3 and p[0] != "leader":
                        out[p[0]] = (p[1], p[2:])
        _anim = out
    return _anim


def have_index() -> bool:
    return bool(_load())


# ------------------------------------------------------------- 3D models
#
# THE SECOND LIBRARY: Kenney's 3D kits — 4,812 .glb across 49 kits
# (CC0), the whole of shorepine/kenney's `3d/` tree, indexed by
# tools/gen_kenney3d_index.py against a local checkout. Served STRIPPED
# AND SELF-CONTAINED: only the accessors surfer.mesh() reads survive
# (glbtools.strip_glb — half the bytes), and every texture the model's
# own image URIs name is EMBEDDED in the binary chunk, so a model is
# ONE file that renders with `surfer.mesh(bytes)` and no second
# argument. Two models from two kits in one app folder would otherwise
# fight over one `colormap.png` name, and the loser would silently wear
# the winner's palette. Reading the URIs off the model rather than
# assuming a colormap is what admits all three texture styles the kits
# actually use: none (the vertex-coloured Nature Kit), one shared
# colormap (most), and per-model textures (Retro Urban, Blocky
# Characters).
INDEX3D = HERE / "kenney3d_index.tsv"

_models: list | None = None          # (path, tris, bytes, kit, coll, id)


def _rows_of(p: Path, width: int):
    out = []
    if p.is_file():
        with p.open(encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= width and parts[0] and parts[0] not in (
                        "path", "kit"):
                    out.append(tuple(parts[:width]))
    return out


def models_load() -> list:
    global _models
    if _models is None:
        rows = []
        if INDEX3D.is_file():
            with INDEX3D.open(encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 4 or not p[0] or p[0] == "path":
                        continue
                    # tolerate the pre-collection 4-column index: coll
                    # defaults to kenney (everything then WAS), id none
                    rows.append((p[0], int(p[1]), int(p[2]), p[3],
                                 p[4] if len(p) > 4 else "kenney",
                                 p[5] if len(p) > 5 else ""))
        _models = rows
    return _models


_model_by_id: dict | None = None


def model_id_path(code: str) -> str | None:
    """The one model this id names, or None — the sprites' own column,
    drawn from the same well (assetid probes against the whole library,
    so no model id can ever collide with a sprite id)."""
    global _model_by_id
    if _model_by_id is None:
        _model_by_id = {i: p for p, _t, _b, _k, _c, i in models_load() if i}
    return _model_by_id.get(assetid.normalise(code))


def have_models() -> bool:
    return bool(models_load())


def model_exists(path: str) -> bool:
    return any(p == path for p, *_r in models_load())


def model_same_but_case(path: str) -> str | None:
    low = (path or "").lower()
    for p, *_r in models_load():
        if p.lower() == low:
            return p
    return None


def _model_hit(row) -> dict:
    p, tris, nbytes, kit, coll, mid = row
    hit = {"path": p, "name": p.rsplit("/", 1)[-1][:-4], "tris": tris,
           "bytes": nbytes, "kit": kit, "coll": coll, "id": mid,
           "kind": "3d"}
    # models ride the same vision-label file as the sprites, keyed by
    # their own 3d/ path — the pass labels a locally-rendered tile
    lab = _label_name(p)
    if lab:
        hit["label"] = lab
    return hit


def find_models(query: str, limit: int = MAX_HITS,
                offset: int = 0) -> tuple[list[dict], int]:
    """Search the model index: every term in the path, `3d` claimed by
    parse_filters and so never ANDed. Size/colour/anim filters are about
    pixels and mean nothing here; they are ignored rather than refused,
    so a query built by atlas's sliders still answers.

    Sorted exact-stem-first then shortest path — the 2D ranking's rule,
    for its reason: after browsing atlas somebody NAMES a model, and
    `coin` should put `coin.glb` above `block-coin.glb`.
    """
    terms, _f = parse_filters(query)
    # AN ID IS AN ANSWER, NOT A QUERY — the sprites' rule, verbatim.
    for t in terms:
        if assetid.looks_like_id(t):
            p = model_id_path(t)
            if p:
                return [_model_hit(r) for r in models_load()
                        if r[0] == p], 1
            return [], 0
    hits = []
    want = {t.lower() for t in terms}
    lmap = labels()
    for row in models_load():
        # A TERM MATCHES THE PATH, THE LABEL, **OR THE COLLECTION** —
        # the sprites' rule plus the collections column: `bigball
        # spatula` narrows to the collection, and `kenney tree` works
        # even though no kenney path contains the word.
        low = row[0].lower()
        lab = lmap.get(row[0], "")
        if all(t in low or t in lab or t == row[4] for t in terms):
            hits.append(_model_hit(row))
    hits.sort(key=lambda h: (0 if h["name"].lower() in want else 1,
                             1 if not (want and all(
                                 w in (h.get("label") or "").lower()
                                 for w in want)) else 0,
                             len(h["path"]), h["path"]))
    total = len(hits)
    n = max(1, min(limit, MAX_HITS))
    off = max(0, min(int(offset or 0), total))
    return hits[off:off + n], total


def fetch_model(path: str) -> bytes:
    """One model, stripped and self-contained, cached. Raises KeyError
    on a path the index has not got — the index is the allowlist, the
    sprites' own rule, and the only thing that ever reaches the network
    is a path from a file we shipped.

    THE MODEL SAYS WHICH TEXTURES IT NEEDS: its own image URIs, resolved
    against its kit folder (the repo lays kits out so "Textures/x.png"
    beside a model IS at `3d/<kit>/Textures/x.png`), each fetched and
    embedded. A texture that cannot be fetched is skipped rather than
    fatal — the face keeps its base colour, mesh.c's own rule — so one
    missing PNG costs a flat-coloured model and not a 500."""
    if not model_exists(path):
        raise KeyError(path)
    # A LOCAL COLLECTION IS SERVED FROM THE DEPLOY'S OWN DISK — stored
    # already stripped, so this read IS the served bytes. bigball is why
    # the branch exists: its provenance is a commercial game, so it
    # never goes in the public repo the kenney collection fetches from;
    # this repo is private and the image carries the 23 MB.
    parts = path.split("/")
    if len(parts) == 3:
        local = HERE / "collections" / parts[1] / parts[2]
        if local.is_file():
            return local.read_bytes()
    key = "glb_" + re.sub(r"[^A-Za-z0-9._-]", "_", path)
    cached = CACHE / key
    if cached.is_file():
        return cached.read_bytes()
    with urllib.request.urlopen(RAW + urllib.parse.quote(path),
                                timeout=FETCH_TIMEOUT) as r:
        raw = r.read()
    js, _bin = glbtools.read_glb(raw)
    base = path.rsplit("/", 1)[0]
    uris: dict[str, bytes] = {}
    for im in js.get("images", ()):
        uri = im.get("uri")
        if not uri or uri in uris:
            continue
        try:
            with urllib.request.urlopen(
                    RAW + urllib.parse.quote("%s/%s" % (base, uri)),
                    timeout=FETCH_TIMEOUT) as r:
                uris[uri] = r.read()
        except Exception:      # noqa: BLE001 — flat colour beats a 500
            pass
    data = glbtools.strip_glb(raw, embed_uris=uris)
    try:
        # write-then-rename, fetch()'s rule: the batch endpoint fetches
        # in parallel and a half-written cache file is a truncated model.
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE / (key + ".%d.tmp" % os.getpid())
        tmp.write_bytes(data)
        os.replace(tmp, cached)
    except OSError:
        pass
    return data


def model_filename(path: str) -> str:
    """What an app folder calls a model: its own stem, `coin.glb`.

    NOT an id: the 2D ids exist because thirty-one files share a name,
    and this library is 75 descriptive stems where a collision across
    kits is rare enough to see coming (find_models shows both). The stem
    is what somebody reads in atlas and what the code opens."""
    return path.rsplit("/", 1)[-1]


# Size filters, written inline in the query the way somebody would say
# them: `grass maxw=32`, `ship min=16 max=64`. Parsed OUT of the terms so
# one text box does the whole job — which is what the device wants, and
# what "green grass max w=32" will want when colours land.
_FILTER = re.compile(r"^(min|max)(w|h)?=(\d+)$")


# A FILTER, NOT A SEARCH TERM. `animated` is a word that could plausibly
# be in a path, so it has to be claimed deliberately -- left as a term it
# would be ANDed against the path and match the handful of files with
# "animated" in the name rather than the 177 animations. It is the same
# bargain the size filters make, and the same one `color_words` makes
# from the other direction.
_ANIM_WORDS = ("animated", "anim")

# ...and `3d` is the same bargain again: it picks WHICH LIBRARY, the
# sprites or the glTF models, so it can never be a word ANDed against a
# sprite path. `2d` is claimed with it so the pair is symmetrical — a
# query that says `2d` means the sprites it would have meant anyway.
_KIND_WORDS = {"3d": "3d", "model": "3d", "models": "3d", "2d": "2d"}


def parse_filters(query: str) -> tuple[list[str], dict]:
    """-> (search terms, {minw, maxw, minh, maxh, anim}). Unknown words
    stay terms, so a typo searches rather than silently filtering."""
    terms, f = [], {}
    for t in re.split(r"\s+", (query or "").strip().lower()):
        if not t:
            continue
        if t in _ANIM_WORDS:
            f["anim"] = 1
            continue
        if t in _KIND_WORDS:
            f["kind"] = _KIND_WORDS[t]
            continue
        m = _FILTER.match(t)
        if not m:
            terms.append(t)
            continue
        bound, axis, n = m.group(1), m.group(2), int(m.group(3))
        for ax in (axis,) if axis else ("w", "h"):
            f[bound + ax] = n
    return terms, f


_color_words: set | None = None


def color_words() -> set:
    """The colour vocabulary, READ OFF THE INDEX rather than written out.

    The namer's twelve words and this set have to agree or a chip sends a
    term the matcher does not recognise as a colour and silently ANDs it.
    Deriving it from the data means a thirteenth colour needs no edit
    here — the same reason the count in the docs is asserted against the
    file rather than typed into a sentence.
    """
    global _color_words
    if _color_words is None:
        _color_words = {c for _p, _wh, c, _a, _i in _load() if c}
    return _color_words


def _label_name(path: str) -> str:
    """Just the human-readable half of a label — no tags."""
    global _label_names
    if _label_names is None:
        _label_names = {q[0]: q[2] for q in _label_rows()}
    return _label_names.get(path, "")


_label_names: dict | None = None


def _hit(row) -> dict:
    """One index row as the dict every caller downstream expects.

    ONE place, because there are two ways out of find() now — the ID
    short-circuit and the matcher — and a hit missing its `id` from one
    of them is a row atlas draws with no name under it.
    """
    p, wh, col, an, cid = row
    try:
        w, h = (int(x) for x in wh.lower().split("x"))
    except Exception:           # noqa: BLE001 — a malformed index row
        w = h = 0
    hit = {"path": p, "w": w, "h": h, "name": name_of(p), "color": col,
           "id": cid}
    # WHAT IT IS, when anybody has looked. Absent rather than empty for a
    # sprite that has not been through the vision pass, so a caller can
    # tell "nobody has labelled this" from "labelled as nothing".
    lab = _label_name(p)
    if lab:
        hit["label"] = lab
    if an and an != "^":
        try:
            hit["frames"] = int(an)
        except ValueError:
            pass
    return hit


def find(query: str, limit: int = MAX_HITS,
         offset: int = 0) -> tuple[list[dict], int, dict]:
    """The search itself: -> (hits, total, filters).

    Split out from search() because there are two callers wanting two
    shapes — the model wants a text blob, a client wants JSON — and the
    matching rule should not be written twice.
    """
    rows = _load()
    terms, f = parse_filters(query)

    # AN ID IS AN ANSWER, NOT A QUERY — so it short-circuits the whole
    # matcher and returns the ONE sprite it names.
    #
    # It has to happen here rather than in a route of its own, because
    # the point of an ID is that somebody types it into the same box they
    # type `pizza` into, and tells friend "use PBHC4" in the same
    # sentence they would have said "use a pizza". A term that reached
    # the matcher below would be ANDed against the path and match
    # nothing, since the ID is in no path.
    #
    # Anything else in the query is DROPPED, deliberately: an ID already
    # identifies exactly one picture, so `PBHC4 blue maxw=16` can only
    # ever narrow it to nothing, and answering nothing to somebody who
    # named the thing they wanted is the wrong reading of the sentence.
    for t in terms:
        if assetid.looks_like_id(t):
            p = id_path(t)
            if p:
                return [_hit(r) for r in rows if r[0] == p], 1, f
            # A well-formed ID that names nothing is not a search term
            # either. Falling through would search the paths for `PBHC9`
            # and report "no matches", which reads as "the art is gone"
            # rather than "you mistyped one character".
            return [], 0, dict(f, bad_id=assetid.normalise(t))

    # COLOUR WORDS ARE AN **OR** GROUP; everything else is ANDed.
    #
    # A term matching the path OR the colour is what makes `green grass`
    # work at all: Kenney names files `genericItem_color_051`, so the
    # path describes the THING and the colour column describes how it
    # looks. But ANDing two colours cannot ever mean anything, because a
    # sprite has ONE dominant colour — measured on this index, `green
    # grass` is 212 hits, `blue grass` is 4 and `green blue grass` is 0.
    # So a caller who wants "green or blue grass" — which is exactly what
    # a row of colour chips is for — had no way to ask, and the honest
    # reading of several colours is a UNION.
    #
    # Non-colour terms keep their old meaning entirely: they are still
    # ANDed and still match the path or the colour, so nothing that
    # worked before answers differently now unless it named two colours,
    # in which case it used to answer nothing.
    vocab = color_words()
    colors = [t for t in terms if t in vocab]
    words = [t for t in terms if t not in vocab]
    lmap = labels()
    hits = []
    for p, wh, col, an, _cid in rows:
        # A CONTINUATION FRAME IS NOT A RESULT. The leader carries the
        # whole animation, so `walk` returns one thing you can pick up
        # rather than five that clutter the page.
        if an == "^":
            continue
        # ...AND ONLY THE ANIMATIONS, when asked. `an` is a frame COUNT
        # on a leader and "" on an ordinary sprite, so this is the whole
        # test: 182 of them out of 48,192, which is a filter worth a
        # checkbox rather than a query nobody would guess.
        if f.get("anim") and not an:
            continue
        # A TERM MATCHES THE PATH, THE COLOUR, **OR THE LABEL** — one
        # more OR on a rule that already had two, so nothing that
        # matched before stops matching. `lab` is "" for every sprite
        # that has not been through the vision pass, which is the
        # normal case and costs nothing.
        low = p.lower()
        lab = lmap.get(p, "")
        if not all(t in low or t == col or t in lab for t in words):
            continue
        if colors and not any(c == col or c in low for c in colors):
            continue
        try:
            w, h = (int(x) for x in wh.lower().split("x"))
        except Exception:       # noqa: BLE001 — a malformed index row
            w = h = 0
        if f.get("minw") and w < f["minw"]:
            continue
        if f.get("maxw") and w > f["maxw"]:
            continue
        if f.get("minh") and h < f["minh"]:
            continue
        if f.get("maxh") and h > f["maxh"]:
            continue
        hits.append(_hit((p, wh, col, an, _cid)))
    # AN EXACT NAME WINS OUTRIGHT, and everything else is shortest-path
    # first. A short path is the plain version of a thing and a long one
    # is a variant buried in a subfolder, so the plain one is almost
    # always what somebody meant — but that heuristic is wrong the
    # moment somebody NAMES a sprite, which is exactly what they do
    # after browsing atlas.
    #
    # Reported: "use the EXPLOSION1 animated thing" came back with a
    # different explosion. EXPLOSION1 is real
    # (2d/Pirate Pack/Effects/explosion1.png, 3 frames) and it ranked
    # THIRD for `explosion`, behind two TANK_EXPLOSION1s with shorter
    # paths — so the model searched, took what was offered first, and
    # was never wrong by its own lights.
    #
    # `name_of` is what atlas SHOWS and what a manifest line is keyed by,
    # so it is the name somebody read and typed back.
    # ...AND A THING THAT **IS** WHAT YOU ASKED FOR BEATS A THING MERELY
    # TAGGED WITH IT. Labels match on the description AND its search
    # words, which is what makes recall good and what makes this tier
    # necessary: `ui/Cursor Pack/Basic/Double/resize_e_diagonal.png` is
    # labelled "pie slice" with `pizza` among its words — a fair tag for
    # a diagonal wedge — and its path is SHORTER than either real
    # pizza's, so shortest-path-first put a mouse cursor at the top of a
    # search for `pizza` and friend would have drawn one.
    #
    # The test is the label's NAME, not its tags: the name is what the
    # sprite was judged to BE and the tags are things it is like.
    want = {t.lower() for t in words}
    hits.sort(key=lambda r: (0 if r["name"].lower() in want else 1,
                             0 if (want and all(
                                 w in (r.get("label") or "").lower()
                                 for w in want)) else 1,
                             len(r["path"]), r["path"]))
    # A FIVE-CHARACTER MISS IS ALMOST ALWAYS A MISTYPED ID, and saying
    # "nothing matched" about one is the least useful true sentence
    # available. `looks_like_id` demands a digit, so a code somebody
    # remembers slightly wrong — or an id from before ids were re-issued
    # — never reaches the short-circuit above and falls through to a
    # word search that was never going to find anything.
    #
    # Reported as exactly that: `JBNLP`, read off atlas, answering no
    # hits with no clue why.
    #
    # Only on a SINGLE term with nothing found, so it cannot shadow a
    # real search: a five-letter word that matches something is a search
    # and stays one.
    if not hits and len(terms) == 1 and not f.get("bad_id"):
        t = assetid.normalise(terms[0])
        if len(t) == assetid.LENGTH and all(c in assetid.ALPHABET
                                            for c in t):
            f = dict(f, bad_id=t)
    total = len(hits)
    n = max(1, min(limit, MAX_HITS))
    off = max(0, min(int(offset or 0), total))
    return hits[off:off + n], total, f


def name_of(path: str) -> str:
    """A Python-literal name for a sprite: `ship_A.png` -> `SHIP_A`."""
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    out = "".join(c if (c.isalnum() or c == "_") else "_" for c in stem).upper()
    if not out or out[0].isdigit():
        out = "A" + out
    return out


def search(query: str, limit: int = MAX_HITS) -> dict:
    """Find art by words in its path — which IS its description.

    Every term has to appear, in any order, so `space ship` narrows and
    does not just return everything with `ship` in it.
    """
    rows = _load()
    if not rows:
        return {"content": "The asset index is not installed on this server.",
                "is_error": True}
    terms, _f = parse_filters(query)
    # THE `3d` TERM PICKS THE OTHER LIBRARY. Same tool, same box — the
    # model says `3d coin` the way a person types it into atlas, and a
    # sprite search never sees the word (parse_filters claimed it).
    if _f.get("kind") == "3d":
        mhits, mtotal = find_models(query, limit)
        if not mhits:
            return {"content": "No 3D model matches %r. There are 4,812 "
                               "low-poly models (castles, dungeons, "
                               "nature, food, vehicles, weapons, whole "
                               "city kits); try a simpler word." % query}
        lines = ["%d 3D models%s:" % (mtotal,
                                      "" if mtotal <= len(mhits) else
                                      " (showing %d)" % len(mhits))]
        lines += ["%s\t%s\t%d tris\t%s kit%s"
                  % (h.get("id") or "?", h["path"], h["tris"], h["kit"],
                     "\t" + h["label"] if h.get("label") else "")
                  for h in mhits]
        return {"content": "\n".join(lines)}
    if not terms:
        return {"content": "Give something to search for.", "is_error": True}
    # AN ID THAT NAMES A MODEL answers the model even without a `3d`
    # term — ids span both libraries and the person reading one off
    # atlas does not know which side it lives on.
    for t_ in terms:
        if assetid.looks_like_id(t_) and not id_path(t_):
            mp_ = model_id_path(t_)
            if mp_:
                h = next(_model_hit(r) for r in models_load()
                         if r[0] == mp_)
                return {"content": "1 3D model:\n%s\t%s\t%d tris\t%s "
                                   "kit%s"
                                   % (h["id"], h["path"], h["tris"],
                                      h["kit"],
                                      "\t" + h["label"]
                                      if h.get("label") else "")}
    hits3, total, f = find(query, limit)
    # THE ID GOES FIRST ON THE LINE, because it is the column that
    # answers the question the path cannot: which of the 31 files called
    # `tile_0106.png` is the slice of pizza. A person browsing atlas
    # reads one off the screen and says "use PBHC4", and this is where
    # the model learns that such a thing exists at all.
    hits = [(h["id"], h["path"], "%dx%d%s" % (h["w"], h["h"],
                                              " " + h["color"] if h["color"]
                                              else ""))
            for h in hits3]
    if not hits:
        if f.get("bad_id"):
            return {"content": "%s is not an id in this library, and "
                               "nothing matches it as a word either. An id "
                               "is five characters and names exactly one "
                               "sprite — check it, or search by what the "
                               "picture IS instead." % f["bad_id"]}
        why = (" with those size limits" if f else "")
        return {"content": "No Kenney art matches %r%s. Try a simpler word "
                           "(ship, tree, coin, arrow, tile) — and if there "
                           "is nothing, draw it with shapes instead."
                           % (query, why)}
    lines = ["%d matches%s:" % (total,
                                "" if total <= len(hits) else
                                " (showing the %d simplest)" % len(hits))]
    lines += ["%s\t%s\t%s%s" % (h["id"], h["path"],
                                  "%dx%d%s" % (h["w"], h["h"],
                                               " " + h["color"]
                                               if h["color"] else ""),
                                  "\t" + h["label"] if h.get("label") else "")
              for h in hits3]
    return {"content": "\n".join(lines)}


def exists(path: str) -> bool:
    return any(p == path for p, _wh, _c, _a, _i in _load())


_by_lower: dict[str, str] | None = None


def same_but_case(path: str) -> str | None:
    """The real path this one differs from only in CASE.

    Kenney's folders are Title Case with a lower-case `2d` in front --
    `2d/Background Elements/cloud1.png` -- and a model writing that from
    memory drops a capital about as often as it keeps one. Reported from
    a real session: `2d/Background elements/cloud1.png`, one letter out,
    which by_basename then reported as SIX ambiguous candidates and
    refused. The file was right there.

    This is not a guess the way a basename match is: there is at most one
    path per lower-cased spelling in a case-sensitive index, so a hit is
    the file, not a candidate for it.
    """
    global _by_lower
    if _by_lower is None:
        _by_lower = {}
        for p, _wh, _c, _a, _i in _load():
            _by_lower.setdefault(p.lower(), p)
    return _by_lower.get((path or "").lower())


_by_base: dict[str, list[str]] | None = None


def by_basename(path: str) -> list[str]:
    """Every real path with this path's FILENAME.

    A model remembers Kenney's filenames — they are all over its
    training — and guesses the folder. Reported from a real session:
    `2d/Simple Space/playerShip1_blue.png`, `.../enemyRed1.png`,
    `.../laserBlue01.png`. All three files exist, all three under
    exactly those names, all three in `2d/Space Shooter Remastered/`.
    Refusing them is correct and useless: the index knows where they
    live, so look it up instead of making somebody guess again.
    """
    global _by_base
    if _by_base is None:
        _by_base = {}
        for p, _wh, _c, _a, _i in _load():
            _by_base.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    return _by_base.get(path.rsplit("/", 1)[-1], [])


def fetch(path: str) -> bytes:
    """The PNG bytes, from the cache or from surfer's public repo.

    The path is checked against the index FIRST, so this can never be
    pointed at a URL of somebody else's choosing — the only thing that
    reaches the network is a path that was already in a file we shipped.
    """
    if not exists(path):
        raise KeyError(path)
    key = re.sub(r"[^A-Za-z0-9._-]", "_", path)
    cached = CACHE / key
    if cached.is_file():
        return cached.read_bytes()
    url = RAW + urllib.parse.quote(path)
    with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT) as r:
        data = r.read()
    try:
        # WRITE THEN RENAME. The batch endpoint fetches in parallel, so
        # two requests can want the same sprite at the same moment; a
        # plain write_bytes lets one of them read a half-written file and
        # hand back a truncated PNG. os.replace is atomic on POSIX, so a
        # reader sees either the old file or the whole new one.
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE / (key + ".%d.tmp" % os.getpid())
        tmp.write_bytes(data)
        os.replace(tmp, cached)
    except OSError:
        pass            # a cache that cannot be written is not an error
    return data


# ---------------------------------------------------------------- baking

# A FILE NAME, and a deliberately narrow one: it is written into an app
# folder on somebody's Tulip, so nothing here may be a path. `../../main.py`
# is not a near miss to be sanitised — it fails the match and is refused,
# which is `worldstore.safe_name`'s argument made one step earlier.
#
# IT ACCEPTS AN ID-SHAPED NAME NOW (`PBHC4.png`) as well as a written one
# (`ship.png`), because the server names the file after the sprite and an
# id is upper case and may start with a digit — `39TUJ`, `9886P`. The old
# rule was `[a-z][a-z0-9_]{0,23}`, which refuses both of those.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_]{0,23}\.png$")


def art_filename(path: str) -> str:
    """What an app folder calls this sprite: `PBHC4.png`.

    **THE SPRITE NAMES ITSELF, and the alternatives are both worse.** The
    Kenney filename is not a name — thirty-one of them are `tile_0106.png`,
    so two sprites from two packs collide in one folder and neither says
    which picture it is. A name the model invents (`ship.png`) reads well
    in code and is a dead end the moment anybody asks "which ship?": it
    survives no round trip, and an app somebody downloads from World
    carries pictures whose provenance is gone.

    An id is unique across the library, stable, and the same thing atlas
    prints under the picture — so the file in the folder, the row in the
    index and the code that draws it all say the same five characters.
    """
    return "%s.png" % (path_id(path) or "art")


def describe_art(listing: str) -> str:
    """`PBHC4.png` -> `PBHC4.png - slice of pizza, 18x18 orange`.

    **AN ID IS OPAQUE, WHICH IS THE COST OF NAMING FILES AFTER ONE.** The
    client sends the app folder's listing so the model knows what art is
    already downloaded — and a bare `PBHC4.png` tells it a file exists
    and nothing whatever about the picture. Somebody who saved a sprite
    out of atlas and typed "I downloaded this pizza thing, make it
    bounce" would be talking about a name the model cannot connect to a
    pizza.

    So the server says what each one IS, out of the index it already
    holds: the vision label if that sprite has one, otherwise the Kenney
    path, which is a description for most of the library. NO BYTES EVER
    CROSS — the client sends five characters per picture and this fills
    in the rest locally, which is the whole reason the id is the filename.

    A name that is not an id (art from before this, or a file somebody
    dropped in by hand) is passed through untouched. It is still a
    picture the app has and the model still needs to know about it.
    """
    out = []
    for raw in (listing or "").splitlines():
        name = raw.strip()
        if not name:
            continue
        stem = name[:-4] if name.lower().endswith(".png") else name
        path = id_path(stem) if assetid.looks_like_id(stem) else None
        if not path:
            out.append(name)
            continue
        bits = []
        lab = _label_name(path)
        if lab:
            bits.append(lab)
        for p, wh, col, _a, _i in _load():
            if p == path:
                bits.append(wh + (" " + col if col else ""))
                break
        if path in anim_groups():
            bits.append("an ANIMATION, %d frames"
                        % len(anim_groups()[path][1]))
        # **THE PATH ALWAYS, NOT ONLY WHEN THERE IS NO LABEL** — because
        # the two say different things and the model needs both.
        #
        # A label is what one sprite looks like ON ITS OWN: the vision
        # pass saw each picture in isolation, so `2d/Isometric Nature/
        # naturePack_059_3.png` came back as "lollipop" and its
        # neighbours as "flame" and "mushroom". Every one of those is a
        # fair description of the shape and every one throws away the
        # thing that matters — that they are a SET, from one pack, in one
        # projection.
        #
        # Reported exactly there: "draw a scene out of the isometric
        # nature pictures i have in this app" against a folder of
        # isometric nature pictures, and the model went and downloaded
        # five more, because a flame, a lollipop and a mushroom are not
        # what anybody would build an isometric scene out of. The path
        # says `Isometric Nature` in as many words.
        bits.append(path)
        out.append("%s - %s" % (name, ", ".join(bits)) if bits else name)
    return "\n".join(out)


def parse_manifest(text: str) -> tuple[list[tuple[str, str, int]], list[str]]:
    """`PBHC4 @ 48` a line. -> (wants, complaints).

    A line NAMES A SPRITE — by id, or by its Kenney path — and gives the
    size to bake it at. The file the app folder gets is the sprite's own
    id (see `art_filename`), so there is no left-hand side to choose and
    no way for the name in the folder to disagree with the picture in it.

    **A LEGACY `name = ref @ size` IS ACCEPTED AND ITS NAME IGNORED.**
    The format used to let the model pick the filename, and a model that
    still writes one should not have its whole app refused over a
    spelling. What it does mean is that such an answer's CODE will open
    the name it chose, which nothing wrote — and that is caught, loudly,
    by friend_api's "the code opens X but nothing lists it" check, which
    is a retry with a reason rather than a broken app.

    Deliberately a flat, line-based format rather than JSON: the model
    writes it by hand in a fenced block, and one malformed line should
    cost that line rather than the whole app.
    """
    wants: list[tuple[str, str, int]] = []
    bad: list[str] = []
    seen = set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # The legacy form's name is dropped here and nowhere else.
        if "=" in line:
            _old, _, line = line.partition("=")
            line = line.strip()
        size = DEFAULT_SIZE
        rest = line
        if "@" in rest:
            rest, _, s = rest.rpartition("@")
            try:
                size = int(s.strip())
            except ValueError:
                bad.append("bad size in %r" % raw.strip()[:80])
                continue
        ref = rest.strip().strip('"\'')
        if not ref:
            bad.append("no sprite named in %r" % raw.strip()[:80])
            continue
        # A LINE ENDING `.glb` NAMES A 3D MODEL, and a size on it means
        # nothing — a model is served whole and rendered at whatever
        # radius the code asks for — so the size is ignored rather than
        # bounds-checked. The file the folder gets is the model's own
        # stem (`coin.glb`), which is what atlas prints and the code
        # opens.
        if ref.lower().endswith(".glb"):
            mpath = ref if model_exists(ref) else model_same_but_case(ref)
            if not mpath:
                bad.append("%s: there is no such 3D model — search with a "
                           "`3d` term and copy the path exactly" % ref)
                continue
            name = model_filename(mpath)
            if name in seen:
                continue
            seen.add(name)
            wants.append((name, mpath, 0))
            if len(wants) >= MAX_ASSETS:
                bad.append("more than %d assets asked for; the rest were "
                           "dropped" % MAX_ASSETS)
                break
            continue
        if not (4 <= size <= MAX_SIZE):
            bad.append("%s: size %d is outside 4..%d" % (ref, size, MAX_SIZE))
            continue
        path = ref
        if not exists(path):
            # AN ID IS THE SPELLING TO PREFER, and now the usual one: it
            # names exactly one sprite, so this is a lookup and not a
            # guess.
            if assetid.looks_like_id(path):
                by_id = id_path(path)
                if not by_id:
                    # ...or a MODEL's id: the column spans both
                    # libraries, so "use 5KT6H" resolves wherever the
                    # asset lives.
                    m = model_id_path(path)
                    if m:
                        name = model_filename(m)
                        if name in seen:
                            continue
                        seen.add(name)
                        wants.append((name, m, 0))
                        if len(wants) >= MAX_ASSETS:
                            bad.append("more than %d assets asked for; "
                                       "the rest were dropped" % MAX_ASSETS)
                            break
                        continue
                    bad.append("%s: there is no asset with that id" % ref)
                    continue
                path = by_id
            else:
                # CASE FIRST, because it is not a guess: the same path in
                # a different capitalisation is that path. Silent, too --
                # there is nothing for anybody to decide.
                cased = same_but_case(path)
                if cased:
                    path = cased
                else:
                    # The folder is wrong but the filename may be right —
                    # see by_basename. One match is an answer; several is
                    # a guess, and a guess about which picture somebody
                    # meant is worse than asking.
                    same = by_basename(path)
                    if len(same) == 1:
                        bad.append("%s: %s is really at %s - used that"
                                   % (ref, path.rsplit("/", 1)[-1], same[0]))
                        path = same[0]
                    elif same:
                        bad.append("%s: no %s, and %d files share that "
                                   "name: %s — name it by its id instead"
                                   % (ref, path, len(same),
                                      ", ".join(same[:3])))
                        continue
                    else:
                        bad.append("%s: there is no such Kenney file: %s"
                                   % (ref, path))
                        continue
        name = art_filename(path)
        # THE SAME SPRITE TWICE IS ONE FILE, which the old format could
        # not express: two invented names for one path wrote it twice.
        if name in seen:
            continue
        seen.add(name)
        wants.append((name, path, size))
        if len(wants) >= MAX_ASSETS:
            bad.append("more than %d assets asked for; the rest were dropped"
                       % MAX_ASSETS)
            break
    return wants, bad


def bake(wants: list[tuple[str, str, int]]) -> tuple[dict[str, bytes],
                                                     list[dict]]:
    """-> ({filename: png bytes}, one record per asset).

    **REAL FILES, not an `assets.py` of byte literals.** An app is a
    FOLDER, so a picture goes next to the code as a picture: it can be
    opened, edited in `pixie`, replaced by a better one, or sent to
    somebody through World, and it costs nothing at import. The module
    of literals it replaced also had a failure mode files do not have —
    it was REWRITTEN from each round's manifest, so a second answer that
    forgot to re-declare a name deleted art the code still drew.

    **AN ANIMATION BAKES ITSELF, and the caller never asks.** If the
    path is the leader of an animation group, what lands is the whole
    filmstrip with its `Animation` chunk (see python/anim.py) rather
    than the first frame — so `art.node("walk.png")` on the Tulip comes
    back playing. That is the entire implementation of "animated assets
    just work": the decision is made HERE, from the index, because here
    is the only place that knows the other frames exist.

    Stills are trimmed to their ink before fitting, the same as the app
    icons: sheet art often sits in a padded box, and fitting the box
    makes the drawing smaller than its neighbour's.
    """
    if not wants:
        return {}, []
    out: dict[str, bytes] = {}
    used = []
    groups = anim_groups()
    for name, path, size in wants:
        rec = {"name": name, "path": path, "size": size, "frames": 1}
        # A MODEL IS SERVED WHOLE — stripped, colormap embedded, one
        # self-contained file the code opens with `art.mesh(name)`.
        if name.endswith(".glb"):
            data = fetch_model(path)
            rec["kind"] = "3d"
            rec["tris"] = next((t for p, t, *_r in models_load()
                                if p == path), 0)
            out[name] = data
            rec["bytes"] = len(data)
            used.append(rec)
            continue
        if path in groups:
            png, fw, fh, n = bake_strip(path, size)
            rec["frames"] = n
            rec["frame_w"], rec["frame_h"] = fw, fh
        else:
            data = fetch(path)
            w, h, rgba = decode_png(data, path)
            w, h, rgba = trim(rgba, w, h)
            png = write_png(size, size, fit(rgba, w, h, size))
        out[name] = png
        rec["bytes"] = len(png)
        used.append(rec)
    return out, used


GUIDANCE = """

ART: search_assets(query) finds Kenney art (CC0) by words in its path,
by its DOMINANT COLOUR, and with size filters — all in one query string:
`green grass maxw=32`, `red button`, `ship min=16 max=64`. Colours are
black white grey red orange yellow green cyan blue purple pink brown.
Use size filters when the art has to FIT something.
You may ONLY use paths it returns — there is no other art, and a path
you invent is refused by the server, not silently missing.

**SEARCH BEFORE YOU DRAW.** If the request names a THING — a guy, a
ship, a tree, a coin, a car, a monster — or says sprite, art, picture,
image or "from assets", call search_assets FIRST and use what it
returns. There are 48,192 sprites and it is very unlikely there is
nothing. Drawing it out of circles and rectangles is the FALLBACK for
when the search genuinely comes back empty, not the default: somebody
who asks for a sprite and gets a stick figure made of shapes did not get
what they asked for.

If the request names an exact path, use that path and do not search.

**NEVER WRITE A PATH FROM MEMORY.** Every path you use must have come
back from search_assets IN THIS CONVERSATION. You know Kenney's library
and you will recall real filenames from it — `regularExplosion00.png`,
`playerShip1_blue.png` — and a recalled name is how you end up shipping
a sprite nobody asked for: it is usually a real file, so nothing fails,
and the person gets a picture they did not choose. If you have not
searched for it, you do not have it.

**A CAPITALISED NAME IS A SPRITE SOMEBODY HAS ALREADY CHOSEN.** `atlas`
shows every result by that name — EXPLOSION1, PLAYERRED_WALK,
TANK_EXPLOSION1 — so a request saying "use the EXPLOSION1 one" is
naming a specific picture that person has looked at, not describing a
kind of picture. Search for that exact word: it is ranked first, so the
top hit IS the one they meant. Do not substitute a similar sprite
because its path is shorter or its name is close — a near miss here is
the one mistake they will certainly notice, since they picked it by
eye.

COPY THE PATH EXACTLY as search_assets prints it, folder and all. You
may remember a Kenney FILENAME from somewhere else — `enemyRed1.png`,
`playerShip1_blue.png` — and the folder you remember with it is very
often wrong. Search, then copy.

To use art, emit an ```assets block BEFORE the code, one line each.
**THE NAME ON THE LEFT IS A FILE NAME**: lower case letters, digits and
underscores, ending `.png`. It is not a constant — it is the file the
server writes into the app's folder and the name your code opens.

    ship.png = 2d/Simple Space/ship_A.png @ 48
    rock.png = 2d/Simple Space/meteor_A.png @ 32

A NAME LIKE `SHIP` OR `BG_TILE` IS REFUSED and the picture is not
written, so the app then crashes on the first frame that draws it.
Capitalised names belong in the SEARCH — `EXPLOSION1` is how atlas
shows a sprite somebody picked — never on the left of these lines.

There is no `assets` module and nothing to import. The code opens the
file by name:

    import art
    self.ui.add(art.node("ship.png", x, y))

The number is the size in pixels it is baked at (4..256, square, aspect
kept, transparent padding trimmed). It is a CEILING: art already
smaller than it arrives at its own size rather than being blown up.

**ASK FOR A PICTURE ONCE, AT THE BIGGEST SIZE YOU DRAW IT, AND SCALE ON
THE DEVICE FOR THE REST.** If the same art has to appear at several
sizes — a row of explosions, near and far trees, a zoom — that is
`sp.scale` (uniform, 1/16..16) on the sprite, not two lines here:

    sp = art.node("boom.png", x, y)
    sp.scale = 0.5                      # ...and 1.0, and 2.0, elsewhere

Asking for the same path twice at two sizes is two downloads and two
images on a small machine to do what one attribute does, and on the
device that scale is the PPA's hardware block. Pick the size here when
there is ONE size you draw at; reach for `scale` the moment there are
several. At most 12 assets.

**AN ANIMATION SCALES THE SAME WAY.** `art.node` gives back a playing
filmstrip when the file is an animated one, and `.scale` works on it
exactly as it does on a still — so an explosion at three sizes is still
ONE line here and three scales, and the code is the same either way:

    for x, s in ((80, 0.5), (300, 1.0), (600, 2.0)):
        n = art.node("boom.png", x, 200)
        n.scale = s
        self.ui.add(n)

You do not have to know which kind you got, and must not ask for the
same path twice to get two sizes of it.

3D MODELS: there is a second library — 6,515 low-poly glTF models in
two COLLECTIONS: kenney's 49 kits (castles, dungeons, nature, food,
space stations, vehicles, weapons, city kits) and bigball, 1,703
everyday objects (spatulas, phones, food, furniture, street junk).
Search it by putting `3d` in the query — `search_assets("3d coin")`,
`search_assets("3d spatula")` — and a collection name is a search term
(`3d bigball food`). Every model has a five-character id like the
sprites do, printed by atlas and by this search; an id in an assets
block or a search resolves to its model. Only use 3D when the request
ASKS for it — a request for a sprite means the 2D library.

A model goes in the assets block by its full path, NO size (it is not
pixels):

    3d/food/pizza.glb

The file lands as its own stem (`pizza.glb`) and the code draws it by
rendering into a TRANSPARENT image each frame — `art.mesh` loads it,
the texture is already inside the file:

    import art, surfer

    def build(self):
        self.pizza = art.mesh("pizza.glb")          # loaded once, cached
        S = 96
        self.pimg = surfer.image_new(S, S, 1, True)   # 1 = ARGB: has alpha
        self.pclear = bytes(len(memoryview(self.pimg)))
        self.pspr = surfer.sprite(self.pimg, 200, 100)
        self.ui.add(self.pspr)
        self.angle = 0.0

    def frame(self):
        self.angle += 3.0
        memoryview(self.pimg)[:] = self.pclear      # transparent clear
        self.pizza.render(self.pimg, 18.0, self.angle, 0, 44.0)
        self.pimg.flush()
        self.pspr.damage()
        return True

**THE TARGET MUST BE ARGB AND CLEARED THROUGH THE memoryview, exactly
as above.** `image_new(..., 0, ...)` is opaque RGB565 and `img.fill(c)`
always writes FULL alpha even on ARGB — either one puts the model
inside a solid coloured SQUARE that covers whatever the sprite sits
over, which on any scene with a background looks broken. The zeroed
buffer is the only transparent clear there is; keep the `bytes` from
build() and reassign it each frame (one memcpy, cheap).

render(img, tilt, spin, roll, radius_px) — degrees, radius about 0.46 of
the image size. RENDER SMALL AND SCALE THE SPRITE (`self.pspr.scale = 2`)
rather than rendering big: cost is per rendered pixel, the sprite's
scale is free. One or two small models a frame is cheap; do not render
more than three per frame or bigger than ~160px each. A model is NOT a
sprite: it has no .png, `art.node` cannot open it, and pixel size lines
(`@ 48`) mean nothing on its manifest line.
"""

TOOL = {
    "name": "search_assets",
    "description": ("Search Kenney's CC0 art library (48,192 sprites) by "
                    "words in the file path, which is also its description "
                    "— 'space ship', 'tree', 'coin', 'ui arrow'. Returns "
                    "ID, path and pixel size. These are the ONLY images "
                    "available; a path not returned here cannot be used.\n"
                    "AN ID IS A QUERY ALL BY ITSELF. Every sprite has a "
                    "five-character id in the first column — PBHC4, "
                    "39TUJ — and searching for one returns exactly that "
                    "sprite and nothing else. If the person you are "
                    "talking to names an id, SEARCH FOR IT VERBATIM and "
                    "use what comes back. They are reading it off the "
                    "atlas app, where it is printed under the picture, "
                    "and it is the only way to say WHICH picture: "
                    "thirty-one different files are called "
                    "'tile_0106.png' and one of them is a slice of "
                    "pizza. Do not search for the file name when you "
                    "have been given an id, and never invent one.\n"
                    "SEARCH FOR WHAT THE PICTURE IS, not for a file name. "
                    "Every sprite has been looked at and described, so "
                    "'pizza', 'knight', 'wheat', 'bed' all work even "
                    "where nothing in the path says so — 25,565 of these "
                    "files are called things like 'tile_0106.png', which "
                    "describes nothing. Search the OBJECT you want. A hit "
                    "shows its description in the last column, so you can "
                    "tell which of several is the one you meant.\n"
                    "COLOUR IS A SEARCH TERM: every sprite carries its "
                    "dominant colour, so 'green grass', 'red button', "
                    "'blue tile' all work. The twelve words are black, "
                    "white, grey, red, orange, yellow, green, cyan, blue, "
                    "purple, pink, brown. A term matches the path OR the "
                    "colour, and SEVERAL COLOURS MEAN 'ANY OF THESE': "
                    "'green blue grass' is green grass plus blue grass, "
                    "not the empty set a sprite with one dominant colour "
                    "would otherwise give you. Every other word is still "
                    "ANDed.\n"
                    "SIZE FILTERS GO IN THE QUERY, not in another field: "
                    "'grass maxw=32', 'icon max=24', 'ship min=16 max=64'. "
                    "min/max alone bound BOTH axes, minw/maxw/minh/maxh "
                    "bound one. Reach for them when the art has to fit "
                    "something — a 16x16 tile grid, a row of small icons — "
                    "rather than downscaling a 512px sprite to 16 and "
                    "getting mush.\n"
                    "3D MODELS: put `3d` in the query to search the "
                    "second library instead — 6,515 low-poly glTF "
                    "models: kenney's 49 kits (castles, dungeons, "
                    "nature, food, vehicles, weapons) plus the bigball "
                    "collection, 1,703 everyday objects. '3d coin', "
                    "'3d spatula', '3d bigball food' — a collection "
                    "name is a search term, and every model has a "
                    "five-character id exactly like the sprites. Only "
                    "when the request asks for 3D; a sprite request "
                    "means the 2D library."),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": ("Words that appear in the path, plus "
                                      "optional size filters: maxw=32, "
                                      "min=16, maxh=64.")},
            "limit": {"type": "integer"},
        },
        "required": ["query"],
    },
}


def run_tool(args) -> dict:
    if not isinstance(args, dict):
        args = {}
    try:
        return search(args.get("query", ""), int(args.get("limit") or MAX_HITS))
    except Exception as exc:  # noqa: BLE001
        return {"content": "Asset search error: %s: %s"
                           % (type(exc).__name__, exc), "is_error": True}


if __name__ == "__main__":
    print("index rows:", len(_load()))
    for q in ("space ship", "tree", "coin", "generic items colored 051"):
        r = search(q, 5)
        print("\n== %s\n%s" % (q, r["content"][:400]))


def bake_strip(leader: str, size: int = 0, fps: int = 10) -> tuple:
    """An animation group -> ONE PNG filmstrip. -> (png, fw, fh, frames).

    The frames are trimmed to their ink by whoever drew them, so they are
    different sizes and nothing records how they line up (see python/anim
    for the whole argument). Registration is decided HERE, once, by
    placing each frame in the shared cell — after which the strip is
    correct for anyone who opens it and no consumer needs offsets.

    SCALED AS A WHOLE, never per frame. Fitting each frame to `size`
    independently would scale them by different factors and destroy the
    alignment that was just computed; downscaling the finished strip
    keeps every frame boundary on an exact multiple of the cell, because
    the strip is exactly `n * cell_w` wide.
    """
    got = anim_groups().get(leader)
    if not got:
        raise KeyError(leader)
    action, paths = got
    frames = []
    for p in paths:
        w, h, rgba = decode_png(fetch(p), p)
        frames.append(trim(rgba, w, h))
    anchor = anim.anchor_for(action)
    cw, ch, at = anim.place([(w, h) for w, h, _px in frames], anchor)
    n = len(frames)
    strip = bytearray(cw * n * ch * 4)
    for i, ((w, h, px), (dx, dy)) in enumerate(zip(frames, at)):
        for y in range(h):
            so = y * w * 4
            do = ((dy + y) * cw * n + i * cw + dx) * 4
            strip[do:do + w * 4] = px[so:so + w * 4]
    sw, sh = cw * n, ch
    if size and (cw > size or ch > size):
        if cw >= ch:
            dw, dh = size, max(1, ch * size // cw)
        else:
            dw, dh = max(1, cw * size // ch), size
        strip = downscale(bytes(strip), sw, sh, dw * n, dh)
        cw, ch, sw, sh = dw, dh, dw * n, dh
    png = write_png(sw, sh, bytes(strip))
    return (anim.tag(png, {"frames": n, "fps": fps, "loop": 1,
                           "anchor": anchor, "action": action}),
            cw, ch, n)
