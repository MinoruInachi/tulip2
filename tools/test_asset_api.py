"""Headless test of the asset_search service — `make test-asset-api`.

Split in two on purpose. The SEARCH half is pure index arithmetic and
runs anywhere, including a build box with no network; the PNG half
fetches from raw.githubusercontent and skips itself with a message
rather than failing a machine that is offline (a test that needs the
internet fails on a train, which is the same rule test-clock follows for
NTP).

What is worth asserting here is what a client actually depends on: that
size filters come out of the query rather than needing their own fields,
that the index is the ALLOWLIST — a path nobody indexed is a 404 before
any byte is fetched, which is what makes it safe to serve an arbitrary
string — and that one bad path in a batch does not blank the other
twenty-nine.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "server"))

try:
    from fastapi.testclient import TestClient
except ImportError:
    print("test-asset-api: no fastapi here — "
          "pip install -r server/requirements.txt")
    sys.exit(0)

import asset_api                                    # noqa: E402
import assets                                       # noqa: E402

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-54s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


c = TestClient(asset_api.app)

# ---- the index ---------------------------------------------------------
h = c.get("/health").json()
check("the index is loaded", h.get("index", 0) > 30000, str(h.get("index")))

# ---- filters come out of the QUERY, not out of extra fields ------------
terms, f = assets.parse_filters("green grass maxw=32 min=8")
check("filters parse out of the query", f == {"maxw": 32, "minw": 8,
                                              "minh": 8}, str(f))
check("...leaving the words to search on", terms == ["green", "grass"],
      str(terms))
terms, f = assets.parse_filters("maxw=notanumber ship")
check("a typo searches rather than silently filtering",
      "maxw=notanumber" in terms and not f, "%s %s" % (terms, f))

d = c.get("/api/assets/search", params={"q": "grass maxw=32"}).json()
check("every hit obeys the filter",
      d["hits"] and all(x["w"] <= 32 for x in d["hits"]),
      str([x["w"] for x in d["hits"]][:6]))
wide = c.get("/api/assets/search", params={"q": "grass"}).json()
check("...and the filter actually narrows it",
      d["total"] < wide["total"], "%d vs %d" % (d["total"], wide["total"]))
check("a hit carries what a client needs to draw and name it",
      set(d["hits"][0]) >= {"path", "w", "h", "name"}, str(d["hits"][0]))
check("the name is a usable Python literal",
      assets.name_of("2d/Simple Space/ship_A.png") == "SHIP_A",
      assets.name_of("2d/Simple Space/ship_A.png"))
check("...even when the file starts with a digit",
      assets.name_of("x/01_thing.png")[0].isalpha(),
      assets.name_of("x/01_thing.png"))

# ---- colour is a search term -------------------------------------------
# The third index column exists because Kenney names files
# `genericItem_color_051.png`: the path describes the THING, the colour
# column describes how it looks, and both have to work in one box.
d = c.get("/api/assets/search", params={"q": "green grass maxw=32"}).json()
check("`green grass maxw=32` finds green grass",
      d["hits"] and all(x["color"] == "green" and x["w"] <= 32
                        for x in d["hits"]),
      str([(x["color"], x["w"]) for x in d["hits"]][:4]))
check("...and a hit reports its colour", "color" in d["hits"][0])
plain = c.get("/api/assets/search", params={"q": "grass maxw=32"}).json()
check("...and the colour word narrowed it",
      d["total"] < plain["total"], "%d vs %d" % (d["total"], plain["total"]))
check("the index carries a colour for most of the library",
      sum(1 for _p, _wh, col, _anim in assets._load() if col) > 39000,
      str(sum(1 for _p, _wh, col, _anim in assets._load() if col)))

# THE COUNT IN THE PROSE MUST MATCH THE DATA. It did not: the docs said
# "eleven words" in three places while listing all twelve, which a reader
# has to stop and count to catch — and the model reads that sentence as
# its tool description. Tying the number to the index means the next
# colour added cannot leave the prose behind.
_colors = {c for _p, _wh, c, _anim in assets._load() if c}
check("the index uses exactly the vocabulary the namer defines",
      len(_colors) == 12, "%d: %s" % (len(_colors), sorted(_colors)))
_desc = assets.TOOL["description"]
check("...and every one of them is named in the tool description",
      all(c in _desc for c in _colors),
      str(sorted(c for c in _colors if c not in _desc)))
check("...which claims the right number",
      ("%d words" % len(_colors)) in _desc.replace("twelve", "12 words")
      or "twelve" in _desc,
      _desc[_desc.find("words are") - 30:_desc.find("words are") + 10])

check("an empty query is refused", c.get("/api/assets/search",
                                         params={"q": ""}).status_code == 400)

# ---- the index is the allowlist ---------------------------------------
# Without this, `path` is a URL fragment somebody else chooses.
for bad in ("../../etc/passwd", "2d/nope.png", "https://example.com/x.png"):
    check("refused before any fetch: %s" % bad[:28],
          c.get("/api/assets/png", params={"path": bad}).status_code == 404)

# ---- the bytes (needs the network) ------------------------------------
SHIP = "2d/Simple Space/ship_A.png"
try:
    assets.fetch(SHIP)
    online = True
except Exception as exc:                            # noqa: BLE001
    # SKIP ONLY FOR A NETWORK FAILURE. This once swallowed a real bug —
    # `exists()` was still unpacking the index as 2-tuples after the
    # colour column landed, and the whole PNG half quietly "skipped"
    # with `too many values to unpack`. A test that treats every
    # exception as "no internet" reports green on a broken server.
    online = False
    net_ish = any(w in type(exc).__name__.lower() or w in str(exc).lower()
                  for w in ("url", "http", "socket", "dns", "timeout",
                            "connection", "resolve", "unreachable"))
    if not net_ish:
        print("\nFAIL: the PNG half did not fail for a network reason: "
              "%s: %s" % (type(exc).__name__, exc))
        sys.exit(1)
    print("\n(no network: skipping the PNG half — %s)" % exc)

if online:
    r = c.get("/api/assets/png", params={"path": SHIP, "size": 48})
    check("a sprite comes back as a PNG", r.status_code == 200
          and r.content[:4] == b"\x89PNG", str(r.status_code))
    check("...marked immutable, because a pinned ref cannot change",
          "immutable" in (r.headers.get("cache-control") or ""),
          str(r.headers.get("cache-control")))

    r = c.post("/api/assets/pngs",
               json={"paths": [SHIP, "2d/nope/missing.png"], "size": 32})
    d = r.json()
    check("a batch returns the ones it has", SHIP in d["pngs"])
    check("...and names the one it does not, rather than failing the batch",
          d["missing"] == ["2d/nope/missing.png"], str(d["missing"]))

print()
if fails:
    print("FAIL (%d):" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)

# ---- a filter that can stand ALONE --------------------------------------
# `parse_filters` claims `animated`, so a search for it leaves no terms —
# and the endpoint's "say what to look for" guard was written when every
# filter was a SIZE, where that really is the same sentence as an empty
# query. It is not the same for this one: 177 sprites out of 39,713 is a
# set worth browsing, and it is exactly what ticking the box with nothing
# typed means. Reported as `search failed: 400`.
r = c.get("/api/assets/search", params={"q": "animated"})
check("`animated` alone is a search, not an empty query",
      r.status_code == 200 and r.json()["total"] > 0,
      "%s %s" % (r.status_code, r.text[:60]))
check("...and every hit really is one",
      all(h.get("frames", 0) > 1 for h in r.json()["hits"]),
      str([h.get("frames") for h in r.json()["hits"][:5]]))
# ...but a SIZE alone still is not. "everything, but small" is not a
# search, and the guard is still doing its job for the case it was
# written for.
r = c.get("/api/assets/search", params={"q": "maxw=32"})
check("a size filter alone is still refused", r.status_code == 400,
      str(r.status_code))
r = c.get("/api/assets/search", params={"q": ""})
check("...and so is nothing at all", r.status_code == 400,
      str(r.status_code))



# ---- a NAME beats a shorter path ----------------------------------------
# Somebody browsing atlas reads names — EXPLOSION1, TANK_EXPLOSION1 — and
# then asks for one by name. Shortest-path-first is the right default and
# exactly wrong here: EXPLOSION1 ranked THIRD for `explosion`, behind two
# TANK_EXPLOSION1s, so "use the EXPLOSION1 animated thing" came back with
# a different explosion and nothing was technically wrong.
r = c.get("/api/assets/search", params={"q": "explosion1"})
first = r.json()["hits"][0]
check("an exact NAME is the first hit", first["name"] == "EXPLOSION1",
      "%s (%s)" % (first["name"], first["path"]))
r2 = c.get("/api/assets/search", params={"q": "explosion"})
check("...while the plain word still ranks by path",
      r2.json()["hits"][0]["name"] != "EXPLOSION1",
      r2.json()["hits"][0]["name"])

print("ASSET API OK")
