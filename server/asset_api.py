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
bytes. And the art lives in surfer's repo at a pinned ref, so the client
would otherwise need to know that ref, that layout and how to downscale —
three things that are this server's business.

**Downscaled here, at the size the caller asked for**, because the
compositor's rule is bake at final size: a sprite scaled at runtime costs
a transformed blit for ever. The same trim-then-fit as the app icons, so
sheet art with padding does not come out smaller than its neighbour.

THE BATCH ENDPOINT IS THE ONE THE DEVICE USES. A search returns thirty
sprites and thirty round trips over a phone hotspot is a UI that fills in
over ten seconds; one request with thirty small PNGs in it is one.
base64 costs a third more bytes and buys a JSON body the client already
knows how to read — `net.py` has no multipart parser and does not want
one.
"""

from __future__ import annotations

import base64
import io
import os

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
DEFAULT_SIZE = 48


def _size(n: int | None) -> int:
    return max(8, min(int(n or DEFAULT_SIZE), assets.MAX_SIZE))


@app.get("/health")
def health() -> dict:
    return {"ok": True, "index": len(assets._load()), "ref": assets.SURFER_REF}


@app.get("/api/assets/search")
def search(q: str = "", limit: int = 30) -> dict:
    """Words that must all appear in the path, plus size filters written
    inline (`grass maxw=32`, `ship min=16 max=64`)."""
    if not assets.have_index():
        raise HTTPException(status_code=503, detail="no asset index here")
    terms, _f = assets.parse_filters(q)
    if not terms:
        raise HTTPException(status_code=400, detail="say what to look for")
    hits, total, filters = assets.find(q, limit)
    return {"hits": hits, "total": total, "filters": filters,
            "shown": len(hits)}


_path_set: set[str] | None = None


def _paths() -> set[str]:
    """The allowlist, built once. Rebuilt never — the index is a file
    read at import and this process does not outlive a deploy."""
    global _path_set
    if _path_set is None:
        _path_set = {p for p, _wh, _c in assets._load()}
    return _path_set


def _png(path: str, size: int) -> bytes:
    """One sprite, trimmed and fitted to `size`. Raises on a bad path."""
    # THE INDEX IS THE ALLOWLIST. A path that is not in it is refused
    # before a byte is fetched — the same rule the generator lives under,
    # and the reason this can serve arbitrary strings safely: without it
    # `path` is a URL fragment somebody else chooses.
    # A set, not a scan: this runs per sprite in a batch of forty-eight,
    # and `any()` over 39,713 rows for each of them is 1.9 million string
    # compares a request.
    if path not in _paths():
        raise HTTPException(status_code=404, detail="not in the index")
    data = assets.fetch(path)
    w, h, rgba = assets.decode_png(data, path)
    w, h, rgba = assets.trim(rgba, w, h)
    return assets.write_png(size, size, assets.fit(rgba, w, h, size))


@app.get("/api/assets/png")
def png(path: str, size: int = DEFAULT_SIZE) -> Response:
    return Response(content=_png(path, _size(size)), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=31536000, "
                                              "immutable"})


class PngsRequest(BaseModel):
    paths: list[str]
    size: int = DEFAULT_SIZE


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
    out, missing = {}, []
    for p in want:
        try:
            out[p] = base64.b64encode(_png(p, size)).decode("ascii")
        except Exception:       # noqa: BLE001 — one bad path, not a bad batch
            missing.append(p)
    return {"pngs": out, "missing": missing, "size": size}
