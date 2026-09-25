"""Headless test of the TULIP WORLD service — `make test-world-api`.

Runs against a TEMPORARY store, so it never touches a real one: `WORLD_DIR`
is pointed at a fresh directory before `worldstore` is imported, because
that module reads the env var at import time and a test that had to
remember to reset it would eventually forget.

What is worth asserting here is what a client depends on and what an
attacker would try, which are mostly the same list seen from two sides:

  * a name is taken exactly once, whatever case it was typed in;
  * a token is required by everything that writes, and one person cannot
    touch another's item;
  * THE BYTES COME BACK IDENTICAL — that is the entire promise of a file
    board, and base64/encoding bugs are exactly what break it silently;
  * a name like `../../etc/passwd` is stored and returned INERT, and the
    blob it points at is an integer on disk. This is the one that would
    matter most if it broke, so it is checked from both ends;
  * the caps actually refuse rather than truncating, because a silently
    truncated upload is a corrupt file somebody downloads later.
"""
import os
import shutil
import sys
import tempfile

# Before the import, for the reason in the docstring.
# UNDER /tmp deliberately: `durable()` decides by that prefix (the same
# heuristic friend's store.py uses), and macOS's default temp dir is
# /var/folders, which would quietly report itself as a durable volume
# and leave the ephemeral branch untested.
TMP = tempfile.mkdtemp(prefix="tulip_world_test_", dir="/tmp")
os.environ["WORLD_DIR"] = TMP
# The real cost is right for a server and wrong for a test that makes a
# dozen accounts; the schema stores rounds per row, so this is honest.
os.environ["WORLD_PBKDF2_ROUNDS"] = "1000"
# Small enough to actually reach in a test; the ceiling itself is what
# is being checked, not the production number.
os.environ["WORLD_MAX_KV_KEYS"] = "5"

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "server"))

try:
    from fastapi.testclient import TestClient
except ImportError:
    print("test-world-api: no fastapi here — "
          "pip install -r server/requirements.txt")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(0)

import world_api                                    # noqa: E402
import worldstore as ws                             # noqa: E402

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-56s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


c = TestClient(world_api.app)
with c:                                     # fires the startup hook
    # ---- signing up ----------------------------------------------------
    r = c.post("/api/world/register",
               json={"name": "brian", "password": "hunter2hunter2",
                     "email": "b@example.com", "mail_ok": True})
    check("register returns a token", r.status_code == 200 and
          len(r.json().get("token", "")) > 20, str(r.status_code))
    TOK = r.json()["token"]

    r = c.post("/api/world/register",
               json={"name": "BRIAN", "password": "somethingelse1"})
    check("a taken name is refused whatever the case", r.status_code == 409,
          str(r.status_code))

    r = c.post("/api/world/register",
               json={"name": "shorty", "password": "abc"})
    check("a short password is refused", r.status_code == 400,
          str(r.status_code))

    r = c.post("/api/world/login",
               json={"name": "brian", "password": "wrong-password"})
    check("a wrong password is refused", r.status_code == 401,
          str(r.status_code))

    r = c.post("/api/world/login",
               json={"name": "nobody-at-all", "password": "wrong-password"})
    check("an unknown name gives the SAME answer", r.status_code == 401 and
          "Wrong name or password" in r.json().get("detail", ""),
          "leaks which names exist")

    r = c.post("/api/world/login",
               json={"name": "brian", "password": "hunter2hunter2"})
    check("login returns a working token", r.status_code == 200 and
          len(r.json().get("token", "")) > 20, str(r.status_code))

    r = c.get("/api/world/me", headers={"X-World-Token": TOK})
    check("me() knows who I am", r.json().get("name") == "brian")

    # a second person, for the ownership checks
    r = c.post("/api/world/register",
               json={"name": "someone_else", "password": "password-two"})
    OTHER = r.json()["token"]

    # ---- uploading -----------------------------------------------------
    r = c.post("/api/world/upload?name=notes.txt&kind=file",
               content=b"hello world")
    check("upload without a token is refused", r.status_code == 401,
          str(r.status_code))

    BLOB = bytes(range(256)) * 64           # every byte value, twice over
    r = c.post("/api/world/upload?name=demo.bin&kind=file&descr=every%20byte",
               content=BLOB, headers={"X-World-Token": TOK})
    check("upload accepted", r.status_code == 200, str(r.status_code))
    ITEM = r.json()["id"]

    r = c.get("/api/world/item/%d/download" % ITEM)
    check("THE BYTES COME BACK IDENTICAL", r.content == BLOB,
          "%d bytes in, %d out" % (len(BLOB), len(r.content)))
    check("download is octet-stream, never a guess",
          r.headers.get("content-type", "").startswith(
              "application/octet-stream"),
          r.headers.get("content-type", ""))

    r = c.get("/api/world/item/%d" % ITEM)
    it = r.json()["item"]
    check("the description survived the query string",
          it["descr"] == "every byte", it["descr"])
    check("the item knows its owner", it["owner"] == "brian", it["owner"])

    r = c.post("/api/world/upload?name=&kind=file", content=b"x",
               headers={"X-World-Token": TOK})
    check("a nameless upload gets a fallback name",
          r.status_code == 200 and r.json()["name"] == "untitled",
          r.json().get("name", ""))

    # A SPACED NAME IS REFUSED AT THE DOOR, with the reason. An item's
    # name is also its kv high-score shelf and the shelf charset has no
    # space in it, so "WIP tower defense" was a game whose scores
    # 400'd silently at game over — on somebody ELSE's machine. The
    # refusal has to say so, or it reads as a server being fussy.
    r = c.post("/api/world/upload?name=my%20cool%20game&kind=folder",
               content=b"x", headers={"X-World-Token": TOK})
    check("a name with a space is refused, not stored",
          r.status_code == 400, str(r.status_code))
    check("...and the refusal names the kv shelf as the reason",
          "high-score" in r.json().get("detail", ""),
          r.json().get("detail", ""))

    r = c.post("/api/world/upload?name=x&kind=sideways", content=b"x",
               headers={"X-World-Token": TOK})
    check("an unknown kind is refused", r.status_code == 400,
          str(r.status_code))

    r = c.post("/api/world/upload?name=empty&kind=file", content=b"",
               headers={"X-World-Token": TOK})
    check("an empty upload is refused", r.status_code == 400,
          str(r.status_code))

    big = b"\0" * (world_api.MAX_UPLOAD + 1)
    r = c.post("/api/world/upload?name=big&kind=file", content=big,
               headers={"X-World-Token": TOK})
    check("an oversized upload is REFUSED, not truncated",
          r.status_code == 413, str(r.status_code))

    # ---- the traversal case, from both ends -----------------------------
    r = c.post("/api/world/upload?name=..%2F..%2Fetc%2Fpasswd&kind=file",
               content=b"not really passwd", headers={"X-World-Token": TOK})
    evil = r.json()
    check("a traversing name is neutered on the way in",
          "/" not in evil["name"] and ".." not in evil["name"],
          evil["name"])
    check("...and the blob on disk is an integer",
          ws.blob_path(evil["id"]).exists() and
          ws.blob_path(evil["id"]).name == str(evil["id"]))
    r = c.get("/api/world/item/%d/download" % evil["id"])
    disp = r.headers.get("content-disposition", "")
    fname = disp.split('filename="', 1)[-1].rstrip('"') if '"' in disp else ""
    check("...and the filename it hands back is inert",
          fname and "/" not in fname and "\\" not in fname
          and ".." not in fname, repr(disp))
    # the belt-and-braces one: nothing was created outside the store
    check("nothing was written outside WORLD_DIR",
          not os.path.exists("/tmp/etc/passwd"))

    # ---- icons ---------------------------------------------------------
    PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    r = c.post("/api/world/item/%d/icon" % ITEM, content=PNG,
               headers={"X-World-Token": TOK})
    check("an icon attaches", r.status_code == 200, str(r.status_code))
    r = c.post("/api/world/item/%d/icon" % ITEM, content=b"GIF89a not a png",
               headers={"X-World-Token": TOK})
    check("a non-PNG is refused by its MAGIC", r.status_code == 400,
          str(r.status_code))
    r = c.post("/api/world/item/%d/icon" % ITEM, content=PNG,
               headers={"X-World-Token": OTHER})
    check("somebody else cannot attach an icon to my item",
          r.status_code == 403, str(r.status_code))
    r = c.get("/api/world/item/%d/icon" % ITEM)
    check("the icon comes back as a png",
          r.status_code == 200 and r.content == PNG)

    # THE BATCH, which is what the board's list actually calls. The two
    # things worth asserting are that the bytes survive base64 intact and
    # that an id with NO icon is absent rather than an error — the
    # client's miss path is "not in the map", so an error or a null here
    # would be a row that never draws.
    import base64 as _b64
    r = c.post("/api/world/icons", json={"ids": [ITEM, 999999]})
    got = r.json()["icons"]
    check("a screenful of icons comes back in one request",
          r.status_code == 200 and _b64.b64decode(got[str(ITEM)]) == PNG,
          str(sorted(got)))
    check("an id with no icon is absent, not an error",
          "999999" not in got, str(sorted(got)))
    r = c.post("/api/world/icons", json={"ids": list(range(500))})
    check("an oversized batch is refused", r.status_code == 400,
          str(r.status_code))
    r = c.get("/api/world/files")
    mine = [i for i in r.json()["items"] if i["id"] == ITEM]
    check("the listing SAYS which items have one",
          bool(mine) and mine[0].get("icon") is True,
          str(mine[:1]))

    # ---- ABOUT: the public half of an account ---------------------------
    #
    # THE WHOLE POINT IS WHAT IS NOT HERE. An e-mail is returned by ONE
    # route — `/me`, gated on your own token — and by nothing else, which
    # is why `worldstore.person` names its columns instead of handing
    # back the row: a field added to `person` tomorrow is private until
    # somebody deliberately publishes it.
    r = c.post("/api/world/about", content="hello, I make drum machines",
               headers={"X-World-Token": TOK})
    check("about saves", r.status_code == 200, str(r.status_code))
    r = c.get("/api/world/me", headers={"X-World-Token": TOK})
    check("...and my own account hands it back",
          r.json()["about"] == "hello, I make drum machines", str(r.json()))
    check("...along with my e-mail, which is MINE to see",
          "email" in r.json())

    r = c.get("/api/world/person/brian")
    p = r.json()["person"]
    check("anybody can look somebody up", r.status_code == 200, str(p))
    check("...and gets the blurb", p["about"] == "hello, I make drum machines")
    check("...AND NO E-MAIL, EVER", "email" not in p, str(sorted(p)))
    check("...nor anything else from the row",
          sorted(p) == ["about", "items", "name", "since"], str(sorted(p)))
    check("...and it counts what they have put up", p["items"] >= 1, str(p))
    # The name is matched the way sign-in matches it — a person tapped
    # in the chat is whatever case they typed.
    r = c.get("/api/world/person/BRIAN")
    check("...found whatever case the name was tapped in",
          r.status_code == 200 and r.json()["person"]["name"] == "brian")
    r = c.get("/api/world/person/nobody-at-all")
    check("...and somebody who is not there is a 404",
          r.status_code == 404, str(r.status_code))

    r = c.post("/api/world/about", content="x" * (world_api.MAX_ABOUT + 1),
               headers={"X-World-Token": TOK})
    check("an oversized about is REFUSED, not truncated",
          r.status_code == 413, str(r.status_code))
    r = c.get("/api/world/person/brian")
    check("...and the old one survived the refusal",
          r.json()["person"]["about"] == "hello, I make drum machines")
    r = c.post("/api/world/about", content="anything")
    check("...and a stranger cannot write mine", r.status_code == 401,
          str(r.status_code))
    # A newline is the whole reason this rides in the BODY rather than
    # the query string, so it had better survive.
    r = c.post("/api/world/about", content="line one\nline two",
               headers={"X-World-Token": TOK})
    check("a multiline about round-trips",
          c.get("/api/world/person/brian").json()["person"]["about"]
          == "line one\nline two")
    r = c.post("/api/world/about", content="", headers={"X-World-Token": TOK})
    check("...and it can be cleared again",
          c.get("/api/world/person/brian").json()["person"]["about"] == "")

    # ---- `from:` in the search box --------------------------------------
    #
    # A FILTER IN THE QUERY, not a mode the app is silently in: tapping
    # somebody's count on their card puts `from:pokey` in the box and
    # runs it, so what you get is a search you can read, edit and clear.
    _p = ws.parse_query
    check("from: is pulled out of the words", _p("from:brian") == ("", "brian"))
    check("...whatever its case", _p("FROM:Brian") == ("", "Brian"))
    check("...leaving the words either side of it",
          _p("drums from:brian loops") == ("drums loops", "brian"),
          str(_p("drums from:brian loops")))
    check("...and a bare word that merely starts with from is a word",
          _p("fromage") == ("fromage", ""))
    check("...and `from:` with nothing after it is not a filter",
          _p("from:") == ("from:", ""), str(_p("from:")))
    check("...and two of them mean the last, since two owners match none",
          _p("from:a from:b") == ("", "b"), str(_p("from:a from:b")))

    r = c.get("/api/world/files?q=from:brian")
    _mine = r.json()["items"]
    check("a from: search returns that person's things",
          _mine and all(i["owner"] == "brian" for i in _mine),
          str([i["owner"] for i in _mine[:4]]))
    check("...and the total counts only those",
          r.json()["total"] == len(_mine), str(r.json()["total"]))
    check("...matched case-insensitively, as a tapped name is",
          len(c.get("/api/world/files?q=from:BRIAN").json()["items"])
          == len(_mine))
    check("...and somebody with nothing up gets an empty list, not an error",
          c.get("/api/world/files?q=from:nobody-at-all").json()["items"] == [])
    # ...AND IT COMBINES, which is what makes it a term rather than a mode.
    _one = _mine[0]["name"] if _mine else ""
    if _one:
        r = c.get("/api/world/files?q=from:brian %s" % _one)
        check("...and words beside it still narrow the search",
              all(i["owner"] == "brian" for i in r.json()["items"])
              and any(i["name"] == _one for i in r.json()["items"]),
              str([i["name"] for i in r.json()["items"]][:4]))
        r = c.get("/api/world/files?q=from:shorty %s" % _one)
        check("...so a name that owns nothing narrows it to nothing",
              r.json()["items"] == [], str(r.json()["items"]))

    # ---- the app tag, and the picture of it running ---------------------
    #
    # An UPLOADER'S CLAIM, which is the whole reason it is only checked
    # for round-tripping here: the service never opens the archive (that
    # is the zip-slip rule), so there is nothing on this side that could
    # verify it. What a client depends on is that what it said is what
    # comes back, and that an older client saying nothing means "no".
    r = c.post("/api/world/upload?name=trippy&kind=folder&descr=a+game&app=1"
               "&built_on=20260818-3",
               content=b"tar bytes", headers={"X-World-Token": TOK})
    APP_ITEM = r.json()["id"]
    check("an upload can say it is an app", r.json().get("app") is True,
          str(r.json()))
    r = c.get("/api/world/item/%d" % APP_ITEM)
    check("...and the listing says so", r.json()["item"]["app"] is True)
    check("...and says it has no picture yet",
          r.json()["item"]["shot"] is False)
    check("...and carries the sender's version",
          r.json()["item"]["built_on"] == "20260818-3",
          str(r.json()["item"].get("built_on")))
    r = c.get("/api/world/item/%d" % ITEM)
    check("an upload that said nothing is not an app",
          r.json()["item"]["app"] is False)
    check("...and its built_on is the empty string, not an absence",
          r.json()["item"].get("built_on") == "",
          str(r.json()["item"].get("built_on")))
    # The cap is a refusal of nonsense, not of the field: a 200-char
    # "version" is stored truncated rather than 500ing or growing rows.
    r = c.post("/api/world/upload?name=verbose&kind=file&built_on=" + "9" * 200,
               content=b"x", headers={"X-World-Token": TOK})
    check("a runaway built_on is capped, and the upload still lands",
          r.status_code == 200 and len(
              c.get("/api/world/item/%d" % r.json()["id"])
              .json()["item"]["built_on"]) <= 20)

    SHOT = b"\x89PNG\r\n\x1a\n" + b"shot" * 60
    r = c.post("/api/world/item/%d/shot" % APP_ITEM, content=SHOT,
               headers={"X-World-Token": TOK})
    check("a screenshot attaches", r.status_code == 200, str(r.status_code))
    r = c.get("/api/world/item/%d/shot" % APP_ITEM)
    check("...and comes back byte for byte",
          r.status_code == 200 and r.content == SHOT)
    check("...as a png, so a browser can show it",
          r.headers.get("content-type") == "image/png")
    r = c.get("/api/world/item/%d" % APP_ITEM)
    check("...and the listing now says it has one",
          r.json()["item"]["shot"] is True)
    r = c.post("/api/world/item/%d/shot" % APP_ITEM, content=b"GIF89a nope",
               headers={"X-World-Token": TOK})
    check("a non-PNG screenshot is refused by its MAGIC",
          r.status_code == 400, str(r.status_code))
    r = c.post("/api/world/item/%d/shot" % APP_ITEM, content=SHOT,
               headers={"X-World-Token": OTHER})
    check("somebody else cannot attach a screenshot to my item",
          r.status_code == 403, str(r.status_code))
    r = c.post("/api/world/item/%d/shot" % APP_ITEM,
               content=b"\x89PNG\r\n\x1a\n" + b"x" * world_api.MAX_SHOT,
               headers={"X-World-Token": TOK})
    check("an oversized screenshot is REFUSED, not truncated",
          r.status_code == 413, str(r.status_code))
    r = c.get("/api/world/item/%d/shot" % ITEM)
    check("an item with no screenshot 404s rather than serving nothing",
          r.status_code == 404, str(r.status_code))

    # ---- the BACKFILL route ---------------------------------------------
    #
    # `tools/world_backfill.py`'s door: everything already on a board
    # predates the flag, and the flag is set at INSERT, so the only other
    # way to give an old row one is to re-upload it — which needs its
    # OWNER's token, and a board is mostly other people's work.
    #
    # It is CLOSED WITHOUT A TOKEN, which is the direction a missing
    # configuration has to fail in: this writes rows nobody signed in for.
    r = c.post("/api/world/admin/tag/%d?app=1" % ITEM)
    check("the backfill route is shut with no admin token",
          r.status_code == 403, str(r.status_code))
    # THE ENVIRONMENT, not a module attribute. The token is read at
    # request time now (server/adminauth.py), which is what lets one
    # secret serve both services and lets the panel accept it as a Basic
    # password as well as a header — and it means a test that pokes a
    # global would be testing something the service no longer consults.
    os.environ["TULIP2_ADMIN_TOKEN"] = "admin-secret-for-the-test"
    ADM = {"X-Admin-Token": os.environ["TULIP2_ADMIN_TOKEN"]}
    r = c.post("/api/world/admin/tag/%d?app=1" % ITEM,
               headers=dict(ADM, **{"X-Admin-Token": "wrong"}))
    check("...and by a WRONG one", r.status_code == 403, str(r.status_code))
    r = c.post("/api/world/admin/tag/%d?app=1" % ITEM, headers=ADM)
    check("an existing item can be tagged after the fact",
          r.status_code == 200 and r.json()["app"] is True, str(r.status_code))
    r = c.get("/api/world/item/%d" % ITEM)
    check("...and the board says so", r.json()["item"]["app"] is True)
    check("...without having been given a picture it has not got",
          r.json()["item"]["shot"] is False)
    r = c.post("/api/world/admin/tag/%d?app=1" % ITEM, content=SHOT,
               headers=ADM)
    check("...and a picture can ride the same request",
          r.status_code == 200 and r.json()["shot"] is True)
    r = c.get("/api/world/item/%d/shot" % ITEM)
    check("...landing where the board serves it from",
          r.status_code == 200 and r.content == SHOT)
    r = c.post("/api/world/admin/tag/%d?app=0" % ITEM, headers=ADM)
    check("...and a tag can be taken off again",
          r.status_code == 200
          and c.get("/api/world/item/%d" % ITEM).json()["item"]["app"]
          is False)
    r = c.post("/api/world/admin/tag/999999?app=1", headers=ADM)
    check("tagging an item that is not there is a 404",
          r.status_code == 404, str(r.status_code))
    r = c.post("/api/world/admin/tag/%d?app=1" % ITEM,
               content=b"GIF89a nope", headers=ADM)
    check("...and a non-PNG is still refused by its magic",
          r.status_code == 400, str(r.status_code))

    # ---- upload AS somebody -------------------------------------------
    #
    # `admin_replace` can repair a row that exists and cannot make one,
    # so the operator could fix somebody's upload but never seed, restore
    # or migrate it. This is that missing verb, and the two things worth
    # pinning are the refusal and the record: it may not INVENT a person,
    # and what it posts is marked as posted by the operator.
    r = c.post("/api/world/admin/upload?owner=%s&name=seeded&kind=file"
               "&descr=put+back+for+them&app=1" % "brian", content=b"hello",
               headers=ADM)
    check("the operator can upload as an existing person",
          r.status_code == 200 and r.json()["owner"] == "brian",
          str(r.status_code) + " " + r.text[:120])
    SEEDED = r.json()["id"]
    check("...and it is recorded as theirs",
          c.get("/api/world/item/%d" % SEEDED).json()["item"]["owner"] == "brian")
    check("...with the description and the app flag it was given",
          c.get("/api/world/item/%d" % SEEDED).json()["item"]["app"] is True)
    check("...and the bytes come back",
          c.get("/api/world/item/%d/download" % SEEDED).content == b"hello")
    check("...marked by_admin on the row, for the operator to audit",
          r.json()["by_admin"] is True)
    check("...and NOT in the public view, or the attribution it just made "
          "would be undone by a badge",
          "by_admin" not in c.get("/api/world/item/%d" % SEEDED).json()["item"])

    # A PERSON WHO DOES NOT EXIST IS A 404, NEVER A NEW ACCOUNT. A board
    # where posting can conjure a name is a board where a name means
    # nothing, so this is the one hard refusal on the route.
    r = c.post("/api/world/admin/upload?owner=nobody-at-all&name=x",
               content=b"hi", headers=ADM)
    check("...but it cannot invent a person", r.status_code == 404,
          str(r.status_code))
    r = c.post("/api/world/admin/upload?owner=%s&name=x&kind=sideways" % "brian",
               content=b"hi", headers=ADM)
    check("...and the kind check is the ordinary upload's",
          r.status_code == 400, str(r.status_code))
    r = c.post("/api/world/admin/upload?owner=%s&name=spaced%%20out" % "brian",
               content=b"hi", headers=ADM)
    check("...and the no-spaces rule is the ordinary upload's too",
          r.status_code == 400, str(r.status_code))
    r = c.post("/api/world/admin/upload?owner=%s&name=x" % "brian",
               content=b"", headers=ADM)
    check("...and an empty body is refused the same way",
          r.status_code == 400, str(r.status_code))
    r = c.post("/api/world/admin/upload?owner=%s&name=x" % "brian",
               content=b"hi")
    check("...and the whole route is shut without the admin token",
          r.status_code == 403, str(r.status_code))

    # An admin upload with no way to carry a picture would be half a
    # verb, so icon and shot take the admin token too -- rather than a
    # second pair of routes duplicating the cap and the magic check.
    r = c.post("/api/world/item/%d/icon" % SEEDED, content=SHOT, headers=ADM)
    check("the operator can put an icon on an item they do not own",
          r.status_code == 200, str(r.status_code))
    r = c.post("/api/world/item/%d/shot" % SEEDED, content=SHOT, headers=ADM)
    check("...and a screenshot", r.status_code == 200, str(r.status_code))
    r = c.post("/api/world/item/%d/icon" % SEEDED, content=b"GIF89a nope",
               headers=ADM)
    check("...with the same magic check as an owner gets",
          r.status_code == 400, str(r.status_code))

    r = c.delete("/api/world/item/%d" % SEEDED,
                 headers={"X-World-Token": TOK})
    check("...and the owner can delete what was posted for them",
          r.status_code == 200, str(r.status_code))

    os.environ.pop("TULIP2_ADMIN_TOKEN", None)
    r = c.post("/api/world/admin/upload?owner=%s&name=y" % "brian",
               content=b"hi", headers=ADM)
    check("...and with no token configured the door is not there at all",
          r.status_code == 403, str(r.status_code))

    # DELETING TAKES THE PICTURE WITH IT. A blob left behind with no row
    # is a file nobody can see and nobody will ever collect, and the shot
    # is the third one of these — it was easy to add to `delete_item` and
    # would have been invisible if it had been missed.
    shot_file = ws.shot_path(APP_ITEM)
    check("the screenshot is on the disk", shot_file.exists())
    c.delete("/api/world/item/%d" % APP_ITEM,
             headers={"X-World-Token": TOK})
    check("...and deleting the item deletes it too", not shot_file.exists())

    # ---- one name, one row ---------------------------------------------
    # A board is a list of things people MADE, not of every time they
    # pressed send. Uploading the same name twice used to put two on it,
    # distinguishable only by a timestamp nobody reads.
    r = c.post("/api/world/upload?name=twice&kind=file&descr=first",
               content=b"one", headers={"X-World-Token": TOK})
    first_id = r.json()["id"]
    r = c.post("/api/world/upload?name=twice&kind=file&descr=second",
               content=b"two!", headers={"X-World-Token": TOK})
    second_id = r.json()["id"]
    rows = [i for i in c.get("/api/world/files").json()["items"]
            if i["name"] == "twice"]
    check("the same name twice is ONE row", len(rows) == 1, str(len(rows)))
    check("...and it is the NEWEST", rows and rows[0]["id"] == second_id,
          str(rows))
    check("...with the new bytes", rows and rows[0]["bytes"] == 4, str(rows))
    check("...and the superseded blob really went",
          c.get("/api/world/item/%d/download" % first_id).status_code
          in (404, 410),
          str(c.get("/api/world/item/%d/download" % first_id).status_code))

    # ANOTHER PERSON'S `twice` IS THEIR OWN. Owner-scoped, or the first
    # person to upload a common name would own it for everybody.
    r = c.post("/api/world/upload?name=twice&kind=file&descr=theirs",
               content=b"mine", headers={"X-World-Token": OTHER})
    check("...but somebody else's same name is their own",
          r.status_code == 200, str(r.status_code))
    rows = [i for i in c.get("/api/world/files").json()["items"]
            if i["name"] == "twice"]
    check("...so the board shows one each", len(rows) == 2, str(len(rows)))

    # ---- what the client asks BEFORE uploading --------------------------
    r = c.get("/api/world/mine?name=twice", headers={"X-World-Token": TOK})
    check("mine finds my own by name",
          r.json()["item"] and r.json()["item"]["id"] == second_id,
          str(r.json()))
    r = c.get("/api/world/mine?name=nothing_like_it",
              headers={"X-World-Token": TOK})
    check("...and answers None for one I have not got",
          r.json()["item"] is None, str(r.json()))
    r = c.get("/api/world/mine?name=twice")
    check("...and refuses to answer without a token",
          r.status_code == 401, str(r.status_code))

    # ---- the download count survives a replace --------------------------
    # The count is about the THING — this person's `twice` — and a new
    # version is the same thing, better. A counter that zeroed on every
    # update would punish exactly the uploads a board wants.
    c.get("/api/world/item/%d/download" % second_id)
    c.get("/api/world/item/%d/download" % second_id)
    r = c.post("/api/world/upload?name=twice&kind=file&descr=third",
               content=b"three", headers={"X-World-Token": TOK})
    third_id = r.json()["id"]
    rows = [i for i in c.get("/api/world/files").json()["items"]
            if i["id"] == third_id]
    check("the download count rides across a replace",
          rows and rows[0]["gets"] == 2, str(rows[:1]))
    c.get("/api/world/item/%d/download" % third_id)
    rows = [i for i in c.get("/api/world/files").json()["items"]
            if i["id"] == third_id]
    check("...and keeps counting from there",
          rows and rows[0]["gets"] == 3, str(rows[:1]))

    # ---- listing -------------------------------------------------------
    r = c.get("/api/world/files")
    lst = r.json()
    # SIX, and every number in that is load-bearing. Four from the
    # uploads above (demo.bin, the nameless one's fallback, the
    # sanitized traversal name, and built_on's `verbose`; the oversized,
    # the empty and the SPACED names were refused and must not count)
    # plus the two `twice` rows, which are two people's, not two of
    # anybody's — the THIRD upload of that name replaced the first
    # rather than adding to it. A listing that grew would mean a
    # refusal landed; one that shrank, a replace that deleted.
    check("the listing has exactly the accepted uploads", lst["total"] == 6,
          str(lst["total"]))
    check("the listing is newest first",
          lst["items"][0]["ts"] >= lst["items"][-1]["ts"])
    r = c.get("/api/world/files?q=every")
    check("search finds by description", r.json()["total"] == 1,
          str(r.json()["total"]))

    # ---- deleting ------------------------------------------------------
    r = c.delete("/api/world/item/%d" % ITEM,
                 headers={"X-World-Token": OTHER})
    check("somebody else cannot delete my item", r.status_code == 404,
          str(r.status_code))
    r = c.delete("/api/world/item/%d" % evil["id"],
                 headers={"X-World-Token": TOK})
    check("I can delete my own", r.status_code == 200, str(r.status_code))
    check("...and the blob really went",
          not ws.blob_path(evil["id"]).exists())

    # ---- chat ----------------------------------------------------------
    r = c.post("/api/world/chat", json={"text": "hello world"})
    check("chat without a token is refused", r.status_code == 401,
          str(r.status_code))

    c.post("/api/world/chat", json={"text": "first"},
           headers={"X-World-Token": TOK})
    c.post("/api/world/chat", json={"text": "second"},
           headers={"X-World-Token": OTHER})
    r = c.get("/api/world/chat")
    m = r.json()
    check("chat comes back OLDEST FIRST",
          [x["text"] for x in m["messages"]] == ["first", "second"],
          str([x["text"] for x in m["messages"]]))
    check("a message knows who said it",
          m["messages"][1]["who"] == "someone_else")

    r = c.get("/api/world/chat?since=%d" % m["last"])
    check("since= makes a quiet room cost an empty list",
          r.json()["messages"] == [])

    c.post("/api/world/chat", json={"text": "a\nb\nc"},
           headers={"X-World-Token": TOK})
    r = c.get("/api/world/chat?since=%d" % m["last"])
    check("newlines collapse so a message cannot draw over the room",
          r.json()["messages"][0]["text"] == "a b c",
          repr(r.json()["messages"][0]["text"]))

    r = c.post("/api/world/chat", json={"text": "   "},
               headers={"X-World-Token": TOK})
    check("an empty message is refused", r.status_code == 400,
          str(r.status_code))

    # ---- the per-app kv drawer -----------------------------------------
    # A game's high-score table: `self.ui.kv_set("high_scores", {...})`
    # from the Tulip side lands here with the APP as the namespace.
    # Reads are open (scores show before anybody signs in); writes take
    # a token, which is what makes "log in to save your high score"
    # true. Both caps REFUSE rather than truncate.
    SCORES = {"brian": 100, "douglas": 80}
    r = c.post("/api/world/kv?app=brick_game&k=high_scores",
               json={"value": SCORES})
    check("kv set without a token is refused", r.status_code == 401,
          str(r.status_code))

    r = c.get("/api/world/kv?app=brick_game&k=high_scores")
    check("a key nobody wrote answers value None, not 404",
          r.status_code == 200 and r.json()["value"] is None,
          str(r.status_code))

    r = c.post("/api/world/kv?app=brick_game&k=high_scores",
               json={"value": SCORES}, headers={"X-World-Token": TOK})
    check("kv set lands", r.status_code == 200, str(r.status_code))
    r = c.get("/api/world/kv?app=brick_game&k=high_scores")
    # note the GET above carries no token: reads are open by design
    check("...and the value comes back as the same dict",
          r.json()["value"] == SCORES, str(r.json()))

    # THE APP IS THE NAMESPACE: another app's identical key is its own.
    r = c.post("/api/world/kv?app=other_game&k=high_scores",
               json={"value": [1, 2, 3]}, headers={"X-World-Token": OTHER})
    check("another app can hold the same key", r.status_code == 200,
          str(r.status_code))
    check("...without touching the first app's",
          c.get("/api/world/kv?app=brick_game&k=high_scores")
          .json()["value"] == SCORES)
    check("...and reads back its own",
          c.get("/api/world/kv?app=other_game&k=high_scores")
          .json()["value"] == [1, 2, 3])

    # last write wins — the whole contract of a score table
    c.post("/api/world/kv?app=brick_game&k=high_scores",
           json={"value": {"brian": 120}}, headers={"X-World-Token": TOK})
    check("a rewrite replaces wholesale",
          c.get("/api/world/kv?app=brick_game&k=high_scores")
          .json()["value"] == {"brian": 120})

    # names are checked, both of them, because they land in SQL and in
    # the query string of every client that ever reads them back
    r = c.get("/api/world/kv?app=../evil&k=x")
    check("a traversing app name is refused", r.status_code == 400,
          str(r.status_code))
    r = c.post("/api/world/kv?app=brick_game&k=has%20space",
               json={"value": 1}, headers={"X-World-Token": TOK})
    check("a key with a space is refused", r.status_code == 400,
          str(r.status_code))
    r = c.post("/api/world/kv?app=brick_game&k=high_scores",
               json={"wrong": 1}, headers={"X-World-Token": TOK})
    check('a body without "value" is refused', r.status_code == 400,
          str(r.status_code))

    r = c.post("/api/world/kv?app=brick_game&k=high_scores",
               json={"value": "x" * (world_api.MAX_KV + 16)},
               headers={"X-World-Token": TOK})
    check("an oversized value is REFUSED, not truncated",
          r.status_code == 413, str(r.status_code))
    check("...and the old value survived the refusal",
          c.get("/api/world/kv?app=brick_game&k=high_scores")
          .json()["value"] == {"brian": 120})

    # the key ceiling is on NEW keys: rewriting forever is the designed
    # use, a fresh key per game played is the abuse it stops
    for i in range(world_api.MAX_KV_KEYS - 1):
        r = c.post("/api/world/kv?app=brick_game&k=k%d" % i,
                   json={"value": i}, headers={"X-World-Token": TOK})
    check("an app fills up to the key ceiling", r.status_code == 200,
          str(r.status_code))
    r = c.post("/api/world/kv?app=brick_game&k=one_too_many",
               json={"value": 0}, headers={"X-World-Token": TOK})
    check("...then a NEW key is refused", r.status_code == 409,
          str(r.status_code))
    r = c.post("/api/world/kv?app=brick_game&k=high_scores",
               json={"value": {"brian": 130}},
               headers={"X-World-Token": TOK})
    check("...while rewriting an existing one still lands",
          r.status_code == 200, str(r.status_code))

    # ---- the admin panel -----------------------------------------------
    # THE TWO DASHBOARDS ARE ONE PAGE NOW, gated by HTTP Basic so the
    # browser carries the credential to every request the page makes.
    # What is worth asserting is the GATE — a panel that can delete
    # accounts and answered without a password would be the worst bug in
    # this repo — and then that each pane's route actually answers.
    import base64 as _b64                              # noqa: E402
    r = c.get("/dashboard", follow_redirects=False)
    check("the old dashboard forwards to the panel",
          r.status_code == 307 and "/admin" in r.headers.get("location", ""),
          str(r.status_code))

    ADMIN_TOK = "admin-secret-for-the-test"
    os.environ["TULIP2_ADMIN_TOKEN"] = ADMIN_TOK

    def basic(tok, who="admin"):
        blob = _b64.b64encode(("%s:%s" % (who, tok)).encode()).decode()
        return {"Authorization": "Basic " + blob}

    r = c.get("/admin")
    check("the panel is shut with no credential", r.status_code == 401,
          str(r.status_code))
    # ...AND IT CHALLENGES, which is the whole reason it is Basic: a 401
    # without this header is a dead end the browser cannot offer to
    # answer, and the operator would see a bare error page instead of a
    # password box.
    check("...and says how to answer",
          "basic" in r.headers.get("www-authenticate", "").lower(),
          r.headers.get("www-authenticate", ""))
    check("a WRONG password is refused",
          c.get("/admin", headers=basic("nope")).status_code == 401)
    check("...and so is the right password under another NAME",
          c.get("/admin", headers=basic(ADMIN_TOK, "root")).status_code == 401)
    r = c.get("/admin", headers=basic(ADMIN_TOK))
    check("the panel serves to the operator",
          r.status_code == 200 and "tulip 2 admin" in r.text,
          str(r.status_code))
    check("...at its slashed path too",
          c.get("/admin/", headers=basic(ADMIN_TOK)).status_code == 200)
    # The script's way in still works on the panel's own routes, because
    # one secret means one secret however it is presented.
    check("...and to a script with the header",
          c.get("/admin", headers=ADM).status_code == 200)

    r = c.get("/admin/api/world/people")
    check("every pane is behind the same gate", r.status_code == 401,
          str(r.status_code))

    # ---- what each pane reads
    people = c.get("/admin/api/world/people",
                   headers=basic(ADMIN_TOK)).json()["people"]
    check("the people pane lists accounts with what they hold",
          any(p["name"] == "brian" and p["items"] >= 1 for p in people),
          str([p["name"] for p in people]))
    # THE E-MAIL IS HERE AND NOWHERE ELSE. `person()` names its columns
    # so the public view can never grow one by accident; the operator is
    # the one caller that is allowed to see it.
    check("...including the e-mail the public view refuses",
          all("email" in p for p in people))
    check("...and the public view still refuses it",
          "email" not in c.get("/api/world/person/brian").json()["person"])

    check("the files pane lists items",
          c.get("/admin/api/world/items",
                headers=basic(ADMIN_TOK)).json()["items"] != [])
    check("the chat pane lists messages",
          "messages" in c.get("/admin/api/world/chat",
                              headers=basic(ADMIN_TOK)).json())
    check("the app-data pane lists the shelf",
          any(x["app"] == "brick_game" for x in
              c.get("/admin/api/world/kv",
                    headers=basic(ADMIN_TOK)).json()["kv"]))

    # ---- and what it can CHANGE
    # ON A SHELF OF ITS OWN, not on brick_game's: this section writes and
    # then deletes, and doing that to a row the rest of the file asserts
    # against would make a later failure a mystery about the wrong thing.
    r = c.post("/admin/api/world/kv", headers=basic(ADMIN_TOK),
               json={"app": "admin_probe", "k": "high_scores",
                     "v": '{"brian": 999}'})
    check("the operator can write a shelf row", r.status_code == 200, r.text)
    check("...and a game reads exactly what was written",
          c.get("/api/world/kv?app=admin_probe&k=high_scores")
           .json()["value"] == {"brian": 999})
    # JSON IS CHECKED AT THE DOOR. This is the one route where a value is
    # typed by hand, so it is the one place a row every reader will throw
    # on would be introduced.
    check("...but not something that is not JSON",
          c.post("/admin/api/world/kv", headers=basic(ADMIN_TOK),
                 json={"app": "admin_probe", "k": "x", "v": "{oops"}
                 ).status_code == 400)
    check("a shelf row can be deleted",
          c.delete("/admin/api/world/kv?app=admin_probe&k=high_scores",
                   headers=basic(ADMIN_TOK)).status_code == 200)
    check("...and is then gone",
          c.get("/api/world/kv?app=admin_probe&k=high_scores")
           .json()["value"] is None)

    mid = c.post("/api/world/chat", json={"text": "moderate me"},
                 headers={"X-World-Token": TOK}).json()["id"]
    check("a chat line can be edited",
          c.post("/admin/api/world/msg/%d" % mid, headers=basic(ADMIN_TOK),
                 json={"text": "moderated"}).status_code == 200)
    check("...and the room shows the edit",
          any(m["id"] == mid and m["text"] == "moderated"
              for m in c.get("/api/world/chat").json()["messages"]))
    check("a chat line can be deleted",
          c.delete("/admin/api/world/msg/%d" % mid,
                   headers=basic(ADMIN_TOK)).status_code == 200)
    check("...and is gone from the room",
          not any(m["id"] == mid
                  for m in c.get("/api/world/chat").json()["messages"]))

    # ---- and what it can change about an ACCOUNT.
    # A THROWAWAY ONE, because this section deletes it: doing that to a
    # person the rest of the file is still using would make every later
    # failure a mystery about the wrong thing.
    r = c.post("/api/world/register",
               json={"name": "victim", "password": "a-password-here",
                     "email": "v@example.com"})
    VTOK = r.json()["token"]
    VID = [p for p in c.get("/admin/api/world/people",
                            headers=basic(ADMIN_TOK)).json()["people"]
           if p["name"] == "victim"][0]["id"]
    c.post("/api/world/upload?name=leftover&kind=file", content=b"bye",
           headers={"X-World-Token": VTOK})
    c.post("/api/world/chat", json={"text": "still here"},
           headers={"X-World-Token": VTOK})

    # The rename, and the column that must move with it: one that left
    # `lname` behind is an account nobody could sign in to again, and
    # nothing else in the service would have noticed.
    check("an account can be renamed",
          c.post("/admin/api/world/person/%d" % VID, headers=basic(ADMIN_TOK),
                 json={"name": "Victim"}).status_code == 200)
    check("...and can still sign in under it, any case",
          c.post("/api/world/login",
                 json={"name": "victim",
                       "password": "a-password-here"}).status_code == 200)
    check("...and a rename onto a TAKEN name is refused",
          c.post("/admin/api/world/person/%d" % VID, headers=basic(ADMIN_TOK),
                 json={"name": "brian"}).status_code == 400)
    # ONLY WHAT IS SENT. A model with defaults would read "the panel did
    # not mention the e-mail" as "set it to empty", and an address would
    # disappear because a blurb was edited.
    check("a blurb can be edited",
          c.post("/admin/api/world/person/%d" % VID, headers=basic(ADMIN_TOK),
                 json={"about": "hello"}).status_code == 200)
    v = [p for p in c.get("/admin/api/world/people",
                          headers=basic(ADMIN_TOK)).json()["people"]
         if p["id"] == VID][0]
    check("...and the e-mail survived an edit that did not mention it",
          v["email"] == "v@example.com" and v["about"] == "hello", str(v))

    # ---- DELETING AN ACCOUNT LEAVES THE WORK STANDING, and that is the
    # operator's own choice. What must not happen is the work becoming
    # INVISIBLE: with an inner join those rows would vanish off the board
    # while still eating the disk, unreachable by the one screen that
    # could clear them. So they list, with no owner on them.
    r = c.delete("/admin/api/world/person/%d" % VID,
                 headers=basic(ADMIN_TOK))
    check("an account can be deleted", r.status_code == 200, r.text)
    check("...and the answer says what was left behind",
          r.json().get("items") == 1 and r.json().get("msgs") == 1, r.text)
    check("...and the session really is over",
          c.get("/api/world/me",
                headers={"X-World-Token": VTOK}).status_code == 401)
    orphans = [i for i in c.get("/admin/api/world/items",
                                headers=basic(ADMIN_TOK)).json()["items"]
               if not i["owner"]]
    check("...their file is still listed, with no owner on it",
          len(orphans) == 1 and orphans[0]["name"] == "leftover",
          str([(i["name"], i["owner"]) for i in orphans]))
    check("...and the PUBLIC board still lists it too",
          any(not i["owner"] for i in
              c.get("/api/world/files").json()["items"]))
    check("...and their chat line is still in the room, unattributed",
          any(m["text"] == "still here" and m["who"] == ""
              for m in c.get("/api/world/chat").json()["messages"]))
    check("an orphan can still be deleted",
          c.delete("/admin/api/world/item/%d" % orphans[0]["id"],
                   headers=basic(ADMIN_TOK)).status_code == 200)

    # ---- the friend proxy ------------------------------------------------
    # It carries the admin token, so anything reachable through it is
    # reachable AS the operator — which is why it is an ALLOWLIST and not
    # a pass-through. There is no friend service here, so a permitted
    # path should fail at the NETWORK (502) and a forbidden one must be
    # refused before a byte goes anywhere (404).
    check("the proxy refuses a route that is not on the list",
          c.get("/admin/api/friend/generate",
                headers=basic(ADMIN_TOK)).status_code == 404)
    check("...and refuses to walk out of /api/friend/",
          c.get("/admin/api/friend/log/../../health",
                headers=basic(ADMIN_TOK)).status_code in (404, 307),
          str(c.get("/admin/api/friend/log/../../health",
                    headers=basic(ADMIN_TOK)).status_code))
    world_api.FRIEND_URL = "http://127.0.0.1:9"     # nothing listens on 9
    check("...and a friend that does not answer is a 502, not an empty tab",
          c.get("/admin/api/friend/stats",
                headers=basic(ADMIN_TOK)).status_code == 502)

    os.environ.pop("TULIP2_ADMIN_TOKEN", None)
    check("with no token set, the panel is not there at all",
          c.get("/admin", headers=basic(ADMIN_TOK)).status_code == 503)
    os.environ["TULIP2_ADMIN_TOKEN"] = ADMIN_TOK
    r = c.get("/api/world/kv/all")
    rows = r.json()["kv"]
    check("kv/all lists what was shelved",
          any(x["app"] == "brick_game" and x["k"] == "high_scores"
              and x["value"] == {"brian": 130} for x in rows),
          str(rows[:2]))
    check("...naming the last writer",
          any(x["k"] == "high_scores" and x["who"] == "brian"
              for x in rows), str(rows[:2]))
    check("...newest write first",
          all(rows[i]["ts"] >= rows[i + 1]["ts"]
              for i in range(len(rows) - 1)))

    # ---- health --------------------------------------------------------
    r = c.get("/health")
    h = r.json()
    check("health reports the store", h["ok"] and h["store"]["people"] == 2,
          str(h.get("store")))
    check("health admits an ephemeral store",
          h["store"]["durable"] is False, "TMP should not be durable")

    # ---- and the EMPIRICAL half ---------------------------------------
    # `durable` answers about the PATH, which is the configuration. A
    # volume that failed to mount leaves an ordinary directory at that
    # same path, so the check passes while every deploy eats the board —
    # exactly the failure it exists to make visible. The boot counter is
    # the fact: it climbs on a disk that survives and reads 1 for ever on
    # one that does not.
    import volume as _vol                              # noqa: E402
    check("health carries a boot count", h["store"].get("boots", 0) >= 1,
          str(h["store"].get("boots")))
    _d = os.path.join(TMP, "vol_probe")
    _first = _vol.note_boot(_d)
    check("a fresh disk starts at 1", _first["boots"] == 1, str(_first))
    check("...and a disk that SURVIVES counts up",
          _vol.note_boot(_d)["boots"] == 2 and
          _vol.note_boot(_d)["boots"] == 3)
    check("...and remembers when it first started",
          _vol.read(_d)["first"] == _first["first"])
    # THE ALARM ITSELF: a wiped disk reads 1 every single time, which is
    # what "boots: 1 after five redeploys" on a live service means.
    shutil.rmtree(_d, ignore_errors=True)
    check("a disk that was THROWN AWAY reads 1 again",
          _vol.note_boot(_d)["boots"] == 1)
    # A marker that cannot be read must not raise: a half-written file
    # after a crash would otherwise take the store down on every boot
    # from then on, with the diagnostic doing more damage than the fault.
    with open(os.path.join(_d, _vol.NAME), "w") as _f:
        _f.write("boots=not a number\n")
    check("a corrupt marker is treated as absent, not as an error",
          _vol.read(_d)["boots"] == 0 and _vol.note_boot(_d)["boots"] == 1)

    # ---- the migration, against a store that PREDATES the columns -------
    #
    # THE ONE THING EVERY OTHER TEST HERE IS BLIND TO. `WORLD_DIR` above
    # is a fresh directory, so `CREATE TABLE IF NOT EXISTS` runs in full
    # and `is_app`/`has_shot` exist by construction — a store built by
    # this build always has them, and a schema change that could not
    # reach a LIVE volume would still pass everything above.
    #
    # What a deploy actually meets is a table that already exists, where
    # the CREATE does nothing at all and the columns never appear. It
    # comes up, lists the board, and 500s on the first row it reads.
    import sqlite3 as _sq                              # noqa: E402
    _old = os.path.join(TMP, "old.db")
    _c = _sq.connect(_old)
    _c.executescript("""
        CREATE TABLE item (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            owner     INTEGER NOT NULL,
            name      TEXT NOT NULL,
            kind      TEXT NOT NULL,
            descr     TEXT,
            bytes     INTEGER NOT NULL,
            sha       TEXT NOT NULL,
            has_image INTEGER NOT NULL DEFAULT 0,
            ts        INTEGER NOT NULL,
            gets      INTEGER NOT NULL DEFAULT 0);
        INSERT INTO item (owner, name, kind, descr, bytes, sha, ts)
             VALUES (1, 'older', 'folder', 'from before', 3, 'abc', 1);
    """)
    _c.commit()
    _before = {r[1] for r in _c.execute("PRAGMA table_info(item)")}
    check("an old store really is missing the columns",
          "is_app" not in _before and "has_shot" not in _before
          and "built_on" not in _before)
    ws._migrate(_c)
    _c.commit()
    _after = {r[1] for r in _c.execute("PRAGMA table_info(item)")}
    check("...and the migration adds them",
          "is_app" in _after and "has_shot" in _after
          and "built_on" in _after, str(sorted(_after)))
    # ...and the PERSON table's own added column, which is the one a
    # live board really has to survive: every account on it predates
    # `about`.
    _c.executescript("""
        CREATE TABLE person (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            lname TEXT NOT NULL UNIQUE, salt BLOB NOT NULL, pw BLOB NOT NULL,
            rounds INTEGER NOT NULL, email TEXT,
            mail_ok INTEGER NOT NULL DEFAULT 0, ts INTEGER NOT NULL);
        INSERT INTO person (name, lname, salt, pw, rounds, email, ts)
             VALUES ('old', 'old', x'00', x'00', 1, 'o@example.com', 1);
    """)
    _c.commit()
    check("an old account really is missing `about`",
          "about" not in {r[1] for r in _c.execute(
              "PRAGMA table_info(person)")})
    _row = _c.execute("SELECT is_app, has_shot FROM item").fetchone()
    check("...leaving every row that was already there a not-an-app",
          tuple(_row) == (0, 0), str(tuple(_row)))
    check("...and the row itself intact",
          _c.execute("SELECT name, descr FROM item").fetchone()[1]
          == "from before")
    # Run on EVERY start, so the second one must be a no-op rather than
    # a duplicate-column error taking the service down after one deploy.
    ws._migrate(_c)
    ws._migrate(_c)
    check("...and running it again does nothing",
          {r[1] for r in _c.execute("PRAGMA table_info(item)")} == _after)
    check("...and the person table gained `about` too",
          "about" in {r[1] for r in _c.execute("PRAGMA table_info(person)")})
    check("...leaving the account that was already there intact, blurbless",
          tuple(_c.execute("SELECT name, email, about FROM person")
                .fetchone()) == ("old", "o@example.com", None))
    _c.close()

shutil.rmtree(TMP, ignore_errors=True)

print()
if fails:
    print("test-world-api: %d FAILED" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("test-world-api: all good")
