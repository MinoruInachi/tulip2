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
    online = False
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
print("ASSET API OK")
