"""asset_search — Kenney art, searched and served as PNG bytes.

    GET  /api/assets/search?q=ship+maxw=64            -> {hits, total, filters}
    POST /api/assets/pngs   {paths:[...], size:48}    -> {pngs:{path: b64}}
    GET  /api/assets/png?path=...&size=48             -> image/png
    GET  /health

A SECOND SERVICE, not more routes on friend, and the reason is what each
one costs. friend's endpoints need an Anthropic key, take a minute, are
rate-limited per IP and are logged as a corpus; this is a static index
and a cache in front of raw.githubusercontent — no key, milliseconds,
and safe to hammer. Sharing a process would put a browsing UI behind
friend's budget and make friend's restarts drop somebody's search.

They share SOURCE, though: `assets.py` is the index, the matcher and the
downscaler for both, so a filter added here is a filter the model gets in
the same commit. Only the running process is separate — the 2.1 MB index
is in the repo either way.

WHY BYTES AND NOT A URL. The client is a Tulip. It has no browser, no
image loader and 6 MiB of filesystem; what `surfer.image()` takes is PNG
bytes. And the art lives in the shorepine/kenney repo at a pinned
commit, so the client
would otherwise need to know that ref, that layout and how to downscale —
three things that are this server's business.

**Downscaled here, at the size the caller asked for**, because the
compositor's rule is bake at final size: a sprite scaled at runtime costs
a transformed blit for ever. The same trim-then-fit as the app icons, so
sheet art with padding does not come out smaller than its neighbour —
unless the caller says `trim=false`, which is how the two callers that
hand somebody a FILE rather than a picture on a screen (atlas's Save,
and pixie) get the art as its author drew it. See `_png`.

THE BATCH ENDPOINT IS THE ONE THE DEVICE USES. A search returns thirty
sprites and thirty round trips over a phone hotspot is a UI that fills in
over ten seconds; one request with thirty small PNGs in it is one.
base64 costs a third more bytes and buys a JSON body the client already
knows how to read — `net.py` has no multipart parser and does not want
one.
"""

from __future__ import annotations

import base64
import concurrent.futures as cf

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import assets

app = FastAPI(title="tulip asset_search")

# A browser page (the friend dashboard, or anything anyone builds) should
# be able to call this; there is nothing here to protect and no cookie to
# steal — it serves CC0 art from a public repo.
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])

MAX_PATHS = 48           # per batch: a screenful, not a scrape
FETCH_WORKERS = 12       # concurrent CDN fetches; see pngs() for the numbers
DEFAULT_SIZE = 48


def _size(n: int | None) -> int:
    return max(8, min(int(n or DEFAULT_SIZE), assets.MAX_SIZE))


@app.get("/health")
def health() -> dict:
    """WHAT IS ACTUALLY RUNNING, not just that something is.

    `colors` is here because a deploy that reports SUCCESS and serves the
    previous build is indistinguishable from one that landed — the colour
    OR change went out, came back SUCCESS, and answered exactly as it had
    before, with nothing anywhere to say which build was talking. A field
    that moves when the code moves is the cheapest possible answer.
    """
    return {"ok": True, "index": len(assets._load()), "ref": assets.KENNEY_REF,
            "colors": sorted(assets.color_words()),
            # ...and for the same reason: an index WITHOUT the id column
            # answers every search exactly as it did before and simply
            # never resolves an id, which is a deploy failure with no
            # symptom until somebody tries to use one.
            "ids": sum(1 for _p, _w, _c, _a, i in assets._load() if i),
            # ...and the LABELS, for the same reason again: a deploy that
            # shipped without them answers every path search exactly as
            # it did before and simply never finds a pizza, which is a
            # failure with no symptom until somebody looks for one.
            "labels": len(assets.labels()),
            # ...and `trim`, which is the WORST of this family so far,
            # because the client's half is what fails silently. Pydantic
            # ignores a field it has never heard of, so a pixie asking
            # `trim: false` of a server built before the flag existed is
            # answered a trimmed sprite with a 200 — indistinguishable
            # from a client that never sent it, and reported exactly
            # that way ("I click edit and it opens as 84x100"). One
            # field, so `/health` says whether the flag is understood
            # before anybody debugs the app.
            #
            # `models` and the `3d` flag are the same family: a deploy
            # without the model index answers every 2D search perfectly
            # and atlas's 3d toggle finds nothing, with no symptom
            # anywhere else.
            "models": len(assets.models_load()),
            "flags": ["anim", "trim", "3d"]}


@app.get("/api/assets/search")
def search(q: str = "", limit: int = 30, offset: int = 0,
           kind: str = "2d") -> dict:
    """Words that must all appear in the path, plus size filters written
    inline (`grass maxw=32`, `ship min=16 max=64`).

    `kind=3d` searches the MODEL index instead — atlas's toggle — and a
    `3d` typed in the query means the same thing, so the box stays the
    whole truth about what was searched whichever way it was said.
    """
    terms, _f = assets.parse_filters(q)
    if kind == "3d" or _f.get("kind") == "3d":
        if not assets.have_models():
            raise HTTPException(status_code=503, detail="no model index here")
        hits, total = assets.find_models(q, limit, offset)
        return {"hits": hits, "total": total, "filters": {"kind": "3d"},
                "shown": len(hits), "offset": max(0, int(offset or 0))}
    if not assets.have_index():
        raise HTTPException(status_code=503, detail="no asset index here")
    # AN EMPTY QUERY IS A BROWSE, and this route no longer refuses one.
    # The 400 was written when every filter was a SIZE — a size alone
    # genuinely meant nothing — then `animated` punched the first hole
    # (177 specific sprites IS something to ask for), and the 3d mode
    # settled it: atlas answers an empty 3d search with the whole model
    # library, and the sprites answering "say what to look for" beside
    # that was two rules for one box. Paging bounds the answer per
    # request, and the scan is the same full pass every query already
    # makes. The MODEL-facing text tool (assets.search) keeps its own
    # refusal — forty of 48,192 tells a model nothing.
    hits, total, filters = assets.find(q, limit, offset)
    return {"hits": hits, "total": total, "filters": filters,
            "shown": len(hits), "offset": max(0, int(offset or 0))}


_path_set: set[str] | None = None


def _paths() -> set[str]:
    """The allowlist, built once. Rebuilt never — the index is a file
    read at import and this process does not outlive a deploy."""
    global _path_set
    if _path_set is None:
        _path_set = {p for p, _wh, _c, _a, _i in assets._load()}
    return _path_set


def _png(path: str, size: int, animate: bool = False, trim: bool = True):
    """One sprite -> (png bytes, w, h, was_scaled). Raises on a bad path.

    THE FLAG IS REPORTED, NOT INFERRED, and that is not tidiness. A
    client comparing the delivered size against the INDEX size gets it
    wrong, because trim() removes transparent padding first: tileGoo is
    64x100 in the index and 64x74 of actual ink, so a caller inferring
    "scaled" from those numbers marks an untouched sprite as scaled and
    tells the user it did not fit. Only this function knows.

    **`trim` IS FOR THE CALLERS THAT PRODUCE A FILE.** Trimming was
    decided for the two that DRAW: a grid where sheet art in a padded
    box comes out visibly smaller than its neighbour, and friend's
    generated apps, where `art.node()` positions by top-left and the
    padding is an offset the code has to guess around. The editor and
    the Save button are neither — they hand somebody a FILE, and the
    file should be the picture as its author drew it. `trim=false` is
    how they say so.

    It is the still path only, and that is not an omission: an
    animation's frames are trimmed and then RE-REGISTERED on a common
    canvas by `bake_strip`, because Kenney trims to the ink and nothing
    anywhere records how the frames line up (python/anim.py). That
    registered canvas IS the alignment, so there is no untrimmed strip
    to ask for.

    SIZE IS A CEILING, NOT A TARGET. A 16x16 icon asked for at 48 used to
    come back as a 48x48 upscale, because `fit` scales to the square it
    is given — so every sprite in a grid looked the same size and a
    pixel-art tile arrived blurred. Now anything that already fits is
    returned AT ITS OWN SIZE and only the oversized are scaled, which is
    what "actual size unless it does not fit" means. The delivered size
    comes back with it, so a client can tell the two cases apart without
    doing the arithmetic again.

    No square padding either: the caller centres it in whatever box it
    has, and padding here would make a 12x40 sprite claim a 40x40 slot.
    """
    # THE INDEX IS THE ALLOWLIST. A path that is not in it is refused
    # before a byte is fetched — the same rule the generator lives under,
    # and the reason this can serve arbitrary strings safely: without it
    # `path` is a URL fragment somebody else chooses.
    # A set, not a scan: this runs per sprite in a batch of forty-eight,
    # and `any()` over 39,713 rows for each of them is 1.9 million string
    # compares a request.
    if path not in _paths():
        raise HTTPException(status_code=404, detail="not in the index")
    # AN ANIMATION COMES BACK AS ONE FILMSTRIP, when the caller asked for
    # animation at all. It is opt-in because the two callers want
    # different things from the same path: atlas wants the thing that
    # moves, and friend baking art into a generated app wants a sprite.
    # A leader is a perfectly good still either way, so neither breaks.
    if animate and path in assets.anim_groups():
        png, fw, fh, n = assets.bake_strip(path, size)
        return png, fw, fh, False, n
    data = assets.fetch(path)
    w, h, rgba = assets.decode_png(data, path)
    if trim:
        w, h, rgba = assets.trim(rgba, w, h)
    if w <= size and h <= size:
        return assets.write_png(w, h, rgba), w, h, False, 0
    if w >= h:
        dw, dh = size, max(1, h * size // w)
    else:
        dw, dh = max(1, w * size // h), size
    return (assets.write_png(dw, dh, assets.downscale(rgba, w, h, dw, dh)),
            dw, dh, True, 0)


@app.get("/api/assets/png")
def png(path: str, size: int = DEFAULT_SIZE,
        anim: bool = False, trim: bool = True) -> Response:
    # `trim` is part of the URL, so the immutable cache below stays
    # honest: the two answers are two resources, not one served twice.
    return Response(content=_png(path, _size(size), anim, trim)[0],
                    media_type="image/png",
                    headers={"Cache-Control": "public, max-age=31536000, "
                                              "immutable"})


class PngsRequest(BaseModel):
    paths: list[str]
    size: int = DEFAULT_SIZE
    anim: bool = False       # animations come back as one filmstrip
    trim: bool = True        # ...and a FILE keeps its padding: see _png


@app.post("/api/assets/pngs")
def pngs(body: PngsRequest) -> dict:
    """Several at once, base64'd — what a device asks for after a search.

    A path that fails does not fail the batch: it lands in `missing` and
    the rest still draw. One sprite the CDN is slow about should not blank
    a screen that had twenty-nine good ones.
    """
    size = _size(body.size)
    want = [p for p in (body.paths or [])][:MAX_PATHS]
    if not want:
        raise HTTPException(status_code=400, detail="no paths")

    # FETCHED IN PARALLEL, and this is the whole latency of the feature.
    # Measured on a cold cache, 28 sprites, sequentially: 5.12 s wall of
    # which 4.89 s (95%) was waiting on raw.githubusercontent, 174 ms a
    # sprite. Decode and downscale were 0.24 s and base64 was unmeasurable.
    # So the answer is not a faster decoder or a smaller payload — it is
    # not waiting one at a time.
    #
    # Threads, not async: the work is urllib blocking on a socket, which
    # releases the GIL, and the CPU part is small enough that the GIL
    # serialising it costs nothing worth restructuring the module for.
    # 12 is polite to a CDN and already turns 28 serial round trips into
    # three waves.
    out, dims, missing = {}, {}, []
    with cf.ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        futures = {pool.submit(_png, p, size, body.anim, body.trim): p
                   for p in want}
        for fut in cf.as_completed(futures):
            p = futures[fut]
            try:
                png_bytes, w, h, was_scaled, frames = fut.result()
                out[p] = base64.b64encode(png_bytes).decode("ascii")
                # w/h are ONE FRAME for an animation, which is what a
                # caller lays out with; the 4th number says how many.
                dims[p] = [w, h, 1 if was_scaled else 0, frames]
            except Exception:   # noqa: BLE001 — one bad path, not a bad batch
                missing.append(p)
    # ...but answered in the order asked, because the client draws a grid
    # and `as_completed` hands them back in whatever order the CDN felt
    # like. A dict preserves insertion order, and a screenful arriving
    # shuffled is a screenful that looks like it loaded wrong.
    ordered = {p: out[p] for p in want if p in out}
    return {"pngs": ordered, "dims": {p: dims[p] for p in ordered},
            "missing": [p for p in want if p in missing], "size": size}


# ------------------------------------------------------------- 3D models

MAX_MODELS = 16          # per batch: a 3D page, and each is 10-100 KB


@app.get("/api/assets/glb")
def glb(path: str) -> Response:
    """One model, stripped and self-contained (colormap embedded) — the
    bytes `surfer.mesh()` takes with no second argument. The index is
    the allowlist, `_png`'s rule."""
    try:
        data = assets.fetch_model(path)
    except KeyError:
        raise HTTPException(status_code=404, detail="not in the index")
    return Response(content=data, media_type="model/gltf-binary",
                    headers={"Cache-Control": "public, max-age=31536000, "
                                              "immutable"})


class GlbsRequest(BaseModel):
    paths: list[str]


@app.post("/api/assets/glbs")
def glbs(body: GlbsRequest) -> dict:
    """A page of models in one request, base64'd — the sprite batch's
    shape for the sprite batch's reason (one wait, not sixteen), with
    `tris` beside each so the client can print the cost without parsing
    glTF. A path that fails lands in `missing` and the rest still come."""
    want = [p for p in (body.paths or [])][:MAX_MODELS]
    if not want:
        raise HTTPException(status_code=400, detail="no paths")
    tris = {p: t for p, t, _b, _k in assets.models_load()}
    out, missing = {}, []
    with cf.ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        futures = {pool.submit(assets.fetch_model, p): p for p in want}
        for fut in cf.as_completed(futures):
            p = futures[fut]
            try:
                out[p] = base64.b64encode(fut.result()).decode("ascii")
            except Exception:   # noqa: BLE001 — one bad path, not a batch
                missing.append(p)
    ordered = {p: out[p] for p in want if p in out}
    return {"glbs": ordered, "tris": {p: tris.get(p, 0) for p in ordered},
            "missing": [p for p in want if p in missing]}
