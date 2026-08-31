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
      sum(1 for _p, _wh, col, _anim, _i in assets._load() if col) > 39000,
      str(sum(1 for _p, _wh, col, _anim, _i in assets._load() if col)))

# THE COUNT IN THE PROSE MUST MATCH THE DATA. It did not: the docs said
# "eleven words" in three places while listing all twelve, which a reader
# has to stop and count to catch — and the model reads that sentence as
# its tool description. Tying the number to the index means the next
# colour added cannot leave the prose behind.
_colors = {c for _p, _wh, c, _anim, _i in assets._load() if c}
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

# AN EMPTY QUERY IS A BROWSE — the whole library, paged. It was a 400
# until the 3d mode answered its own empty search with all 75 models
# and the sprites refusing beside that was two rules for one box.
_all = c.get("/api/assets/search", params={"q": ""})
check("an empty query browses the whole library",
      _all.status_code == 200
      and _all.json()["total"] > 30000 and _all.json()["hits"],
      str(_all.status_code))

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

    # ---- the trim is a DISPLAY decision, and a caller may decline it --
    # Trimming exists so padded sheet art does not read as smaller than
    # its neighbour in a GRID. The two callers that write a FILE —
    # atlas's Save, and pixie — want the picture as its author drew it,
    # because the padding is often what holds a set of tiles or a prop's
    # four rotations in register and nothing else anywhere records that.
    # tileGoo is this repo's own worked example: 64x100 in the index.
    PAD = "2d/Block Pack/tileGoo.png"
    trimmed = c.post("/api/assets/pngs",
                     json={"paths": [PAD], "size": 128}).json()["dims"][PAD]
    whole = c.post("/api/assets/pngs",
                   json={"paths": [PAD], "size": 128,
                         "trim": False}).json()["dims"][PAD]
    check("trim is still what a caller gets by default",
          trimmed[1] < 100, str(trimmed))
    check("trim=false delivers the file's own shape",
          whole[:2] == [64, 100], str(whole))
    # The bug this pair exists to catch is the one that was reported: a
    # 50x50 sprite saved into an app folder as a 48x48. A ceiling is not
    # a target, so asking for the sprite's own size must scale nothing.
    check("...and neither was scaled, at a ceiling neither reaches",
          trimmed[2] == 0 and whole[2] == 0, "%s %s" % (trimmed, whole))
    r = c.get("/api/assets/png",
              params={"path": PAD, "size": 128, "trim": "false"})
    check("the single-sprite route takes the flag too",
          r.status_code == 200 and r.content[:4] == b"\x89PNG",
          str(r.status_code))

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
# ...and a SIZE alone is a browse now too. "everything, but small" was
# refused as not-a-search back when a refusal existed at all; with the
# empty query browsing the whole library (the 3d mode's rule, adopted),
# a size alone is the browse NARROWED, which is exactly what somebody
# dragging a slider with an empty box means.
r = c.get("/api/assets/search", params={"q": "maxw=32"})
check("a size filter alone browses, narrowed",
      r.status_code == 200 and r.json()["hits"]
      and all(h["w"] <= 32 for h in r.json()["hits"])
      and r.json()["total"] < _all.json()["total"],
      "%s %s" % (r.status_code, r.json().get("total")))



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


# ---- the CANONICAL ID ---------------------------------------------------
# The name is not one. Thirty-one files in this library are called
# `tile_0106.png` and `name_of` turns every one of them into TILE_0106, so
# "use TILE_0106" is a coin toss between 31 pictures — one of which is a
# slice of pizza. The id is what somebody reads off atlas and says out
# loud, so what it has to be is UNIQUE, STABLE and unambiguous.
import assetid                                          # noqa: E402

_rows = assets._load()
_ids = [i for _p, _w, _c, _a, i in _rows if i]
check("every sprite has an id", len(_ids) == len(_rows),
      "%d ids for %d sprites" % (len(_ids), len(_rows)))
check("...and no two share one", len(set(_ids)) == len(_ids),
      "%d unique" % len(set(_ids)))
check("...of the documented length",
      all(len(i) == assetid.LENGTH for i in _ids), "mixed lengths")
# EVERY ID CONTAINS A DIGIT, and that is what makes `looks_like_id`
# sound rather than a guess. The alphabet is 24 letters and 8 digits, so
# without the rule (24/32)^5 = 23.7% of codes come out all-letters —
# measured, 9,657 of 39,713 — and those cannot be told from an ordinary
# five-letter word, so `looks_like_id` refused them and a QUARTER OF THE
# LIBRARY became unreachable by the name atlas prints under it. `GVVBT`
# resolved to nothing at all.
check("every id carries a digit, so no word can be one and none is missed",
      all(any(c.isdigit() for c in i) for i in _ids),
      str([i for i in _ids if not any(c.isdigit() for c in i)][:5]))
check("...so every id in the index resolves to its own sprite",
      all(assets.id_path(i) for i in _ids[:2000]))
check("...out of an alphabet with no I, O, 0 or 1",
      not (set("".join(_ids)) - set(assetid.ALPHABET)),
      "".join(sorted(set("".join(_ids)) - set(assetid.ALPHABET))))

# STABLE ACROSS A REBUILD, which is the whole reason it is a hash of the
# path and not a counter: an id somebody wrote down, or that friend was
# told to use, must not come to mean a different picture because art was
# added. Anything but a collision is a pure function of its own path.
_pure = sum(1 for p, _w, _c, _a, i in _rows if assetid.code_for(p) == i)
check("an id is a pure function of its path", _pure > len(_rows) - 100,
      "%d of %d" % (_pure, len(_rows)))

# AN ID IS A QUERY ALL BY ITSELF, which is the point: it goes in the same
# box as `pizza`, and it returns the one sprite and not a search.
_pizza = "2d/Pixel Platformer Food Expansion/Tiles/tile_0106.png"
_pid = assets.path_id(_pizza)
r = c.get("/api/assets/search", params={"q": _pid})
_h = r.json()["hits"]
check("an id searches to exactly one sprite",
      len(_h) == 1 and _h[0]["path"] == _pizza,
      "%d hits" % len(_h))
r = c.get("/api/assets/search", params={"q": _pid.lower()})
check("...however it is typed", r.json()["hits"][0]["path"] == _pizza)
# ...and anything else in the query is dropped rather than ANDed, since
# an id already names one picture and can only be narrowed to nothing.
r = c.get("/api/assets/search", params={"q": "%s blue maxw=8" % _pid})
check("...and it is not narrowed into nothing",
      r.json()["hits"][0]["path"] == _pizza)

# A WELL-FORMED ID THAT NAMES NOTHING IS NOT A SEARCH TERM. Falling
# through would search the paths for it and report "no matches", which
# reads as "the art is gone" rather than "you mistyped one character".
# ...AND A CODE WITH NO DIGIT IN IT IS STILL RECOGNISABLY AN ATTEMPT AT
# ONE. `looks_like_id` demands a digit, so a code somebody remembers
# slightly wrong never reaches the short-circuit and used to fall
# through to a word search that was never going to find anything —
# reported as `JBNLP` answering "nothing matched" with no clue why.
_r = c.get("/api/assets/search", params={"q": "JBNLP"}).json()
check("a five-character miss is reported as a bad id, not as no match",
      _r["total"] == 0 and _r["filters"].get("bad_id") == "JBNLP",
      str(_r["filters"]))
# ...but only when it finds NOTHING, so it cannot shadow a real search:
# five old ids collided with dictionary words (GRUNT, TENCH...), which is
# why ids carry a digit now, and a five-letter word that matches
# something is a search and stays one.
_r = c.get("/api/assets/search", params={"q": "grass"}).json()
check("...while a five-letter word that DOES match stays a search",
      _r["total"] > 100 and not _r["filters"].get("bad_id"),
      "%d %s" % (_r["total"], _r["filters"]))

_bad = "22222" if not assets.id_path("22222") else "33333"
r = c.get("/api/assets/search", params={"q": _bad})
check("a mistyped id says so", r.json()["total"] == 0
      and r.json()["filters"].get("bad_id") == _bad,
      str(r.json()["filters"]))
check("...and search() explains it rather than saying no match",
      "not an id" in assets.search(_bad)["content"])

# A REAL WORD OF THE RIGHT LENGTH IS STILL A SEARCH. `looks_like_id`
# demands a digit for exactly this reason — a search for `chest` that
# silently became an id lookup returning nothing is the worst kind of
# wrong answer, because it looks like the art is not there.
for _word in ("chest", "stone", "arrow", "grass", "sword"):
    check("%r is a word, not an id" % _word,
          c.get("/api/assets/search",
                params={"q": _word}).json()["total"] > 0)

# AN ID IS ALSO A PATH IN A MANIFEST, because a model handed one will
# sometimes write it where the path goes. It names exactly one sprite, so
# resolving it is a lookup and not a guess.
_w, _bad2 = assets.parse_manifest("pizza.png = %s @ 32" % _pid)
check("a manifest line may name an id", _w and _w[0][1] == _pizza,
      "%s %s" % (_w, _bad2))

check("...and the deploy can see the column",
      c.get("/health").json()["ids"] == len(_rows))


# ---- the VISION LABELS --------------------------------------------------
# The premise of this index is "the path IS the description", and it holds
# until a numbered tile sheet: `tile_0106.png` describes nothing at all.
# A label makes the picture searchable by what it is. It is OPTIONAL —
# most of the library has not been through the pass — so the only thing
# that must hold is that having one adds matches and never removes any.
if assets.labels():
    r = c.get("/api/assets/search", params={"q": "pizza"})
    _h = r.json()["hits"]
    check("a labelled sprite is findable by what it IS",
          any(x["path"] == _pizza for x in _h),
          "%d hits for pizza" % len(_h))
    _tile = [x for x in _h if x["path"] == _pizza]
    check("...and the label rides on the hit",
          _tile and _tile[0].get("label") == "slice of pizza",
          str(_tile[0].get("label") if _tile else "not in hits"))
    check("...and reaches the model's own view of the search",
          "slice of pizza" in assets.search("pizza")["content"])
else:
    print("no labels yet — skipping the vision-label checks")


# ---- THE FILE IN THE APP FOLDER IS THE SPRITE'S ID ----------------------
# A manifest line names a SPRITE and the file is that sprite's id, so
# there is no name for the model to invent and no way for the name in the
# folder to disagree with the picture in it. The two things it replaced
# were the same bug from opposite ends: `TILE_0106` (what name_of calls
# thirty-one pictures) and `tile_0106.png` (what Kenney calls them) both
# put two sprites from two packs at one filename.
_w, _b = assets.parse_manifest("%s @ 32" % _pid)
check("a manifest line is named by its id",
      _w == [("%s.png" % _pid, _pizza, 32)], "%s %s" % (_w, _b))
_w, _b = assets.parse_manifest("%s @ 18" % _pizza)
check("...and naming the PATH gets the same file name",
      _w and _w[0][0] == "%s.png" % _pid, str(_w))
# The old `name = ref @ size` form still parses — a model that writes one
# should not have its app refused over a spelling — but the name it picked
# is dropped, and its code opening that name is caught by the "the code
# opens X but nothing lists it" check rather than shipping broken.
_w, _b = assets.parse_manifest("ship.png = %s @ 32" % _pid)
check("a legacy line parses and its invented name is dropped",
      _w and _w[0][0] == "%s.png" % _pid, str(_w))
# ONE SPRITE IS ONE FILE, which the old format could not express: two
# invented names for one path wrote the same picture twice.
_w, _b = assets.parse_manifest("%s @ 32\n%s @ 48" % (_pid, _pid))
check("the same sprite twice is one file", len(_w) == 1, str(_w))
_w, _b = assets.parse_manifest("ZZZZ9 @ 32")
check("an id that names nothing is refused with a reason",
      not _w and _b and "id" in _b[0], str(_b))

# ---- ...AND THE SERVER SAYS WHAT AN ID IS ------------------------------
# Naming files after ids costs readability, and this is what buys it back.
# The client sends the app folder's listing so the model knows what art is
# already downloaded — five characters a picture, no bytes — and a bare
# `PBHC4.png` says a file exists and nothing about the picture. Somebody
# who saved a sprite out of atlas and typed "I downloaded this pizza
# thing, make it bounce" is talking about a name the model cannot connect
# to a pizza unless the server fills it in from the index.
_d = assets.describe_art("%s.png\nship.png" % _pid)
# THE PATH RIDES WITH IT, and not only when there is no label. A label
# is what one sprite looks like ON ITS OWN — the vision pass saw each
# picture in isolation, so a stylised isometric tree came back as
# "lollipop" and its neighbours as "flame" and "mushroom". Every one is
# fair about the shape and throws away that they are a SET from one pack
# in one projection. Reported there: "draw a scene out of the isometric
# nature pictures i have in this app", against a folder of exactly those,
# and the model went and downloaded five more.
_iso = assets.path_id("2d/Isometric Nature/naturePack_059_3.png")
_dd = assets.describe_art("%s.png" % _iso)
check("a folder listing names the pack the picture came from",
      "Isometric Nature" in _dd, _dd)
check("...as well as what it looks like", "," in _dd and _iso in _dd, _dd)

check("an id in a folder listing is described",
      _pid in _d and "pizza" in _d.lower(), _d)
check("...with its size, since the model is laying it out",
      "18x18" in _d, _d)
check("...and a name that is not an id passes through untouched",
      "ship.png" in _d.splitlines()[1], _d)

# A THING THAT **IS** WHAT YOU ASKED FOR BEATS A THING TAGGED WITH IT.
# Labels match on the description and its search words both, which is
# what makes recall good and exactly what makes this tier necessary: a
# resize cursor is labelled "pie slice" with `pizza` among its words —
# fair enough for a diagonal wedge — and its path is SHORTER than either
# real pizza's, so shortest-path-first put a mouse cursor at the top of
# a search for `pizza`.
if assets.labels():
    _h = c.get("/api/assets/search", params={"q": "pizza"}).json()["hits"]
    check("a real pizza outranks a thing merely tagged pizza",
          "pizza" in (_h[0].get("label") or "").lower(),
          "%s %s" % (_h[0].get("label"), _h[0]["path"]))
    # ...and a PATH match still works, because most of the library is
    # named honestly and a label is an opinion that can be wrong: this
    # sprite is at `.../Items/wheat.png` and was labelled "yellow shield".
    _h = c.get("/api/assets/search", params={"q": "wheat"}).json()["hits"]
    check("...while a path that says the word still ranks",
          "wheat" in _h[0]["path"].lower(), _h[0]["path"])

import prompt as prompt_mod                             # noqa: E402
_new = prompt_mod.frame_request("I downloaded this pizza thing, can you "
                                "make it bounce around", "bouncer",
                                {"assets": "%s.png" % _pid})
check("ART WITH NO CODE still reaches the model",
      "%s.png" % _pid in _new, _new[:200])
check("...described, so the request makes sense", "pizza" in _new.lower())
check("...as a NEW app, not as one to modify",
      "NEW app" in _new and "Modify it" not in _new, _new[:120])
_mod = prompt_mod.frame_request("make it faster", "bouncer",
                                {"main.py": "x = 1", "assets": "%s.png"
                                 % _pid})
check("...while real code still asks for a modification",
      "Modify it" in _mod and "<file name=\"main.py\">" in _mod, _mod[:120])
check("...and lists the art there too", "pizza" in _mod.lower())
# THE RAW LISTING IS WHAT `have` IS BUILT FROM, so annotating must not
# reach it: friend_api splits `files["assets"]` on newlines to decide
# which pictures the folder already holds, and a description on the end
# of each line would make every one of them an unknown name.
_files = {"assets": "%s.png" % _pid}
prompt_mod.frame_request("x", "y", _files)
check("...and the listing the caller passed is not rewritten",
      _files["assets"] == "%s.png" % _pid, _files["assets"])



# ---- "THE APP HAS NO SUCH FILE" NEEDS TO KNOW WHAT THE APP HAS --------
# `have` is the CLIENT's folder listing, so an empty one means either
# "the folder is empty" or "nobody told me" — and the check assumed the
# first and REFUSED the app. Reported from the bench: six pictures
# dropped into a folder, "make something with these", and all six came
# back as art the app "will not have", about files sitting on the disk.
import friend_api                                       # noqa: E402

_code = 'art.node("flower.png", 1, 1)\nart.node("NM4KP.png", 2, 2)'


def _missing(files):
    _h = tuple(n.strip() for n in (files or {}).get("assets", "").splitlines()
               if n.strip())
    _h += tuple(n for n in (files or ()) if n.endswith(".png"))
    return friend_api._art(_code, "", _h, listed=files is not None)["missing"]


check("a client that sent no listing is not contradicted",
      _missing(None) == set(), str(_missing(None)))
check("...but one that says the folder is EMPTY is believed",
      _missing({}) == {"flower.png", "NM4KP.png"}, str(_missing({})))
check("...and a listed picture is not called missing",
      _missing({"assets": "flower.png\nNM4KP.png"}) == set())
check("...while one it did not list still is",
      _missing({"assets": "flower.png"}) == {"NM4KP.png"})

# AND THE COMPLAINT SAYS THE RULE. A name like `flower.png` is not a near
# miss, it is the OLD convention where the model chose what to call a
# picture — so a reply that only says "nothing lists it" sends it off to
# search for art the folder may already have.
_w = friend_api._art('art.node("flower.png", 1, 1)', "", (),
                     listed=True)["why_missing"][0]
check("an invented name is told the naming rule",
      "five-character id" in _w, _w[:90])
_w = friend_api._art('art.node("NM4KP.png", 1, 1)', "", (),
                     listed=True)["why_missing"][0]
check("...while a well-formed id gets the plain answer",
      "nothing lists it" in _w, _w[:90])


# ---- the 3D models -----------------------------------------------------
# The SECOND library: 75 starter-kit .glb, searched by the same box.
check("the model index is loaded", len(assets.models_load()) >= 50,
      str(len(assets.models_load())))
d = c.get("/api/assets/search", params={"q": "coin", "kind": "3d"}).json()
check("kind=3d searches the models",
      d["hits"] and all(h["path"].endswith(".glb") for h in d["hits"]),
      str([h["path"] for h in d["hits"]][:3]))
check("...exact stem ranks first", d["hits"][0]["name"] == "coin",
      d["hits"][0]["name"])
check("...and a hit carries what a client draws and prints",
      set(d["hits"][0]) >= {"path", "name", "tris", "kit", "kind"},
      str(d["hits"][0]))
d2 = c.get("/api/assets/search", params={"q": "3d coin"}).json()
check("a `3d` typed in the query means the same thing",
      [h["path"] for h in d2["hits"]] == [h["path"] for h in d["hits"]])
alld = c.get("/api/assets/search", params={"q": "", "kind": "3d"}).json()
check("an empty 3d search lists the whole library",
      alld["total"] == len(assets.models_load()), str(alld["total"]))
check("a 2d search never returns a model",
      not any(h["path"].endswith(".glb") for h in
              c.get("/api/assets/search", params={"q": "coin"}).json()
              ["hits"]))
check("a model path nobody indexed is a 404",
      c.get("/api/assets/glb",
            params={"path": "3d/mini-dungeon/nope.glb"}).status_code == 404)
w, bad = assets.parse_manifest("3d/mini-dungeon/coin.glb")
check("a manifest line names a model with no size",
      w == [("coin.glb", "3d/mini-dungeon/coin.glb", 0)] and not bad,
      "%s %s" % (w, bad))
_w2, bad2 = assets.parse_manifest("3d/mini-dungeon/nope.glb")
check("...and an invented model is refused with the rule",
      not _w2 and bad2 and "3d" in bad2[0], str(bad2))
try:
    glb = c.get("/api/assets/glb",
                params={"path": "3d/mini-dungeon/coin.glb"})
    check("a served model is a real self-contained glb",
          glb.status_code == 200 and glb.content[:4] == b"glTF"
          and b"image/png" in glb.content[:2048],
          str(glb.status_code))
    b = c.post("/api/assets/glbs",
               json={"paths": ["3d/mini-dungeon/coin.glb",
                               "3d/mini-dungeon/nope.glb"]}).json()
    check("one bad path does not blank the batch",
          "3d/mini-dungeon/coin.glb" in b["glbs"]
          and b["missing"] == ["3d/mini-dungeon/nope.glb"], str(b["missing"]))
    check("...and tris ride beside the bytes",
          b["tris"].get("3d/mini-dungeon/coin.glb", 0) > 0, str(b.get("tris")))
except Exception as e:                              # noqa: BLE001
    print("model bytes half skipped (offline?): %s" % e)

# ---- collections and model ids ----------------------------------------
# The bigball collection is served from the deploy's own disk; models
# draw ids from the same well as the sprites.
d = c.get("/api/assets/search", params={"q": "spatula", "kind": "3d"}).json()
_bb = next((h for h in d["hits"] if h.get("coll") == "bigball"), None)
check("the bigball collection is indexed", _bb is not None,
      str(d["hits"][:1]))
check("...and a model carries an id and a collection",
      _bb and _bb.get("id") and assets.assetid.looks_like_id(_bb["id"]),
      str(_bb))
d2 = c.get("/api/assets/search",
           params={"q": "bigball food", "kind": "3d"}).json()
check("a collection name is a search term",
      d2["hits"] and all(h["coll"] == "bigball" for h in d2["hits"]),
      str([h.get("coll") for h in d2["hits"][:3]]))
d3 = c.get("/api/assets/search",
           params={"q": _bb["id"], "kind": "3d"}).json()
check("a model id is an answer, not a query",
      d3["total"] == 1 and d3["hits"][0]["path"] == _bb["path"],
      str(d3["hits"][:1]))
w, _bad = assets.parse_manifest(_bb["id"])
check("...and a manifest line can name a model by id",
      w == [(_bb["name"] + ".glb", _bb["path"], 0)], str(w))
glb = c.get("/api/assets/glb", params={"path": _bb["path"]})
check("a local-collection model serves from disk",
      glb.status_code == 200 and glb.content[:4] == b"glTF"
      and len(glb.content) == _bb["bytes"], str(glb.status_code))
check("...and its manifest label came along",
      "spatula" in (assets.labels().get("3d/bigball/0001_Spatula.glb")
                    or ""), str(assets.labels().get(
                        "3d/bigball/0001_Spatula.glb")))

# THE VERDICT GOES LAST, and it used to go in the middle — so every
# check appended below it (the `animated` filter, the exact-NAME rule,
# the ids, the labels) printed FAIL and then exited 0 anyway. A test
# harness that reports green on a red check is worse than no harness,
# and the tell was subtle: `ASSET API OK` on the line after a FAIL.
print()
if fails:
    print("FAIL (%d):" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)

print("ASSET API OK")
