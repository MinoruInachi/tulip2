"""TULIP WORLD — the BBS half of Tulip: files people share, and one room.

The THIRD Railway service, beside friend and asset-search, and it earns
that the way asset-search did: what each one costs is different. friend
needs an Anthropic key, takes a minute and is rate-limited against a
bill; asset-search is a static index with nothing to lose. This one is
the only one of the three that holds STATE somebody would miss — accounts,
uploads, a chat log — so it is the only one that needs a volume, and
putting it inside friend would mean friend's restarts drop somebody's
upload. `railway.json` already picks the app by variable
(`RAILWAY_APP_MODULE`), so a third service is a variable and no new file.

**UPLOADS ARE A RAW BODY, NOT MULTIPART, AND THAT IS A MEMORY DECISION.**
The obvious two answers both cost more than they look. multipart/form-data
needs `python-multipart` on this side and a parser on the Tulip side that
`net.py` does not have and should not grow. JSON with a base64 payload —
which is what `/api/assets/pngs` does for a screenful of sprites — is
fine for kilobytes and wrong here: base64 is 4 bytes out for every 3 in,
so a 6 MB folder becomes an 8 MB string that has to exist AT THE SAME
TIME as the bytes it was built from, on a machine whose whole heap is
smaller than that. So the body IS the file and the metadata rides in the
query string, where percent-encoding handles a unicode description
without anyone writing a parser. `net.py` already takes a `bytes` body
and arbitrary headers, so the client side of this is one call.

The icon is a SECOND request against the item rather than a second part
of the first, for the same reason: one blob per request means neither
end ever holds two.

**AN ITEM'S PICTURE IS ITS APP ICON, AND NOBODY CHOOSES IT.** It used to
be any PNG at all, picked by hand in a `picture...` dialog at upload
time — and the app never drew it anywhere, so what that dialog actually
did was ask somebody for a file and put it in a drawer. What a board of
shared apps wants is the picture the app ALREADY HAS: the client sends
`<folder>/icon.png` if the folder has one and sends nothing if it does
not, so an icon on the board and an icon in the launcher cannot disagree
— there is one file and it is the app's own. See `python/appicon.py`,
which is down to that one path for the same reason.

The server still checks it is a PNG by its magic and still never opens
the ARCHIVE to go looking for one: extracting a member server-side is
how you get a zip-slip write, and the client already has the folder in
its hands. Bytes in, same bytes out, exactly like the blob.

**AND A SCREENFUL OF ICONS ARRIVES IN ONE REQUEST** (`/api/world/icons`),
which is atlas's rule and was measured there: a round trip per row over
a hotspot fills a list in over ten seconds. base64 costs a third more
bytes and is right here for the same reason it is wrong for an upload —
an icon is a couple of KB, so nothing ever holds two of anything big.

**THE TOKEN IS A HEADER** (`X-World-Token`), never a query parameter —
query strings land in access logs and browser history, and this one is a
password equivalent. The admin token in friend_api.py made the same
choice for the same reason.

WHAT THIS DELIBERATELY DOES NOT DO: scan uploads. It is a file-sharing
board, so the bytes are arbitrary by definition, and every download is a
deliberate act by somebody who read the description — but nothing here
should ever be executed by the server, which is why a blob is stored
under an integer, served with `application/octet-stream`, and never
named by the uploader (see worldstore.py). Rate limits and a size cap
are what stop it being free storage for a stranger.
"""

from __future__ import annotations

import base64
import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pathlib import Path

import adminauth
import worlddiscord
import worldstore as ws

# Caps. Each is an env var because the right number is a property of the
# disk somebody is paying for, not of this code.
MAX_UPLOAD = int(os.getenv("WORLD_MAX_UPLOAD", str(25 * 1024 * 1024)))
# An icon is 32x32 with alpha — a couple of KB. The cap is generous
# rather than tight because somebody's 256px source is still a perfectly
# good icon (the sprite scales it), and because a batch of these is
# base64'd into one answer: 64 of them at the cap would be the only
# route here that could hold real memory, which is what MAX_ICON_BATCH
# is for.
MAX_ICON = int(os.getenv("WORLD_MAX_ICON", str(512 * 1024)))
# A screenshot is a whole screen rather than a 32px mark, so it gets its
# own ceiling — but not a large one: the client scales the capture to
# fit a detail panel before it encodes anything (appshot.MAX_W/MAX_H),
# so a shot arriving anywhere near this has not been through that path.
MAX_SHOT = int(os.getenv("WORLD_MAX_SHOT", str(1024 * 1024)))
MAX_ICON_BATCH = int(os.getenv("WORLD_MAX_ICON_BATCH", "120"))
MAX_DESCR = int(os.getenv("WORLD_MAX_DESCR", "2000"))
MAX_MSG = int(os.getenv("WORLD_MAX_MSG", "400"))
MAX_NAME = 120
# The public blurb on an account. Prose somebody types once, so the
# ceiling is generous and the field is TEXT this server never parses —
# the blobs' posture, applied to a paragraph.
MAX_ABOUT = int(os.getenv("WORLD_MAX_ABOUT", "2048"))
# The per-app key/value drawer. A value is a high-score table, not a
# save file — 16 KB of JSON is hundreds of entries — and the key ceiling
# is what stops one app being free storage a row at a time. Both refuse
# rather than truncate, the upload cap's rule: a silently truncated
# score table is a corrupt one somebody reads later.
MAX_KV = int(os.getenv("WORLD_MAX_KV", str(16 * 1024)))
MAX_KV_KEYS = int(os.getenv("WORLD_MAX_KV_KEYS", "64"))

NO_SPACES = ("No spaces in a name - use - or _ instead. (An app's name "
             "is also its high-score shelf, and a shelf name takes "
             "letters, digits and _-. only.)")


def _upload_name(name: str) -> str:
    """The name a NEW item may wear: safe_name's strip, then ONE
    refusal — no spaces.

    The reason is the kv drawer: an app's item name is also its
    high-score shelf, and `_KV_OK` has no space in it, so a spaced name
    is a game whose scores can never land and which the games tab can
    never list. That failed SILENTLY — the upload worked, the download
    worked, the game ran, and only the shelf 400'd, at game over, on
    somebody else's machine. Refusing at the door with a sentence is
    the one place everybody sees it.

    CREATION ONLY, deliberately: rows that already wear a space keep
    working — lookups (`mine_named`) and download filenames still go
    through bare `safe_name`, because refusing to FIND an old row would
    strand it."""
    safe = ws.safe_name(name)
    if " " in safe:
        raise HTTPException(status_code=400, detail=NO_SPACES)
    return safe


# Per-IP, per-hour. Uploads are the expensive one (disk somebody pays
# for); chat is chatty by nature and cheap, so it gets a lot more room.
LIMIT_UPLOAD = int(os.getenv("WORLD_LIMIT_UPLOAD", "40"))
LIMIT_CHAT = int(os.getenv("WORLD_LIMIT_CHAT", "240"))
LIMIT_REGISTER = int(os.getenv("WORLD_LIMIT_REGISTER", "10"))
LIMIT_KV = int(os.getenv("WORLD_LIMIT_KV", "240"))

MIN_PASSWORD = 8

# The operator's key. It opens the admin panel (below) and the handful of
# routes ordinary tokens cannot express — repairing somebody's broken
# upload in place (admin_replace), posting as an existing owner. ONE
# secret for both services now; `adminauth` holds the reasoning and the
# fallback to the old per-service name. Left unset, none of it exists —
# a deploy that never set it has not grown a door.
ADMIN_ENV_FALLBACK = "WORLD_ADMIN_TOKEN"

# Where the friend half of the panel comes from. A cross-service HTTP hop
# is already this pair's habit (friend asks world who a token belongs
# to); this is the same seam pointed the other way, and it is what lets
# the whole panel be ONE origin behind ONE password.
FRIEND_URL = os.getenv("WORLD_FRIEND_URL",
                       "https://tulip-friend-production.up.railway.app")

app = FastAPI(title="Tulip World")


@app.on_event("startup")
def _startup() -> None:
    ws.setup()
    s = ws.stats()
    # BOOT COUNT IN THE LINE, because this is the line somebody reads
    # when they suspect the disk. `durable` is the path; `boot N` is
    # whether anything has ever survived — see volume.py. Stuck at 1
    # across real redeploys is the alarm the path check cannot raise.
    print("[world] store %s (%s, boot %d) — %d people, %d items, %d messages"
          % (ws.DIR,
             "durable" if s["durable"] else
             "EPHEMERAL — no volume mounted, a redeploy will lose it",
             s.get("boots", 0),
             s["people"], s["items"], s["messages"]), flush=True)


# The web build is a browser and will not call another origin unless the
# server says so — friend_api.py's note applies unchanged. One
# difference: this API DOES hold a credential, so `allow_credentials`
# stays False and the token travels in a header the client sets by hand
# rather than in a cookie a browser would attach on its own. That is what
# keeps "any origin" safe here: a hostile page can send a request, but it
# has no way to make the browser add somebody else's token to it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-World-Token"],
)

# In-memory, one process — friend_api.py's bargain and its caveat: if
# this ever runs on more than one worker these stop being global.
_hits: dict[str, list[float]] = {}


def _rate(kind: str, ip: str, cap: int) -> None:
    key = kind + "|" + ip
    now = time.time()
    seen = [t for t in _hits.get(key, []) if t > now - 3600]
    if len(seen) >= cap:
        raise HTTPException(status_code=429,
                            detail="Slow down - %d %s an hour is the limit."
                                   % (cap, kind))
    seen.append(now)
    _hits[key] = seen


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _flag(s: str) -> bool:
    """A query-string boolean, read forgivingly.

    Metadata rides in the query string here (the header's rule), so a
    flag arrives as text and there is no schema to coerce it. Absent is
    false, which is what makes this additive: a client built before the
    flag existed sends nothing and means no.
    """
    return str(s).strip().lower() in ("1", "true", "yes", "on")


def _is_admin(request: Request) -> bool:
    """Is this the operator? ONE implementation, because several routes
    ask and a gate that is spelled out per route is a gate somebody
    forgets to spell. It now lives in `adminauth`, which knows the two
    ways a caller may present the key — a browser's Basic header and a
    script's X-Admin-Token — and this stays as the name the rest of the
    file already calls."""
    return adminauth.is_admin(request, ADMIN_ENV_FALLBACK)


def _admin(request: Request) -> None:
    """403 — for the ROUTES A SCRIPT USES. The panel's own routes go
    through `_admin_page` instead, which challenges."""
    adminauth.require(request, ADMIN_ENV_FALLBACK)


def _admin_page(request: Request) -> None:
    """401 with a challenge, so the browser puts up its own password box.
    Everything under /admin uses this — see adminauth.require."""
    adminauth.require(request, ADMIN_ENV_FALLBACK, browser=True)


def _me(request: Request) -> dict:
    """The signed-in person, or 401. Every writing route goes through this."""
    who = ws.whoami(request.headers.get("x-world-token", ""))
    if not who:
        raise HTTPException(status_code=401, detail="Sign in first.")
    return who


@app.get("/health")
def health() -> dict:
    return {"ok": True, "store": ws.stats(), "max_upload": MAX_UPLOAD}


@app.get("/dashboard")
def dashboard() -> RedirectResponse:
    """THERE IS ONE PANEL NOW, and it is not here.

    This used to be a public read-only view of the board, the room and
    the kv drawer, with friend keeping a separate token-gated one of its
    own — two pages, two auth stories, two things to keep in step, and
    between them no way to actually change anything. They are one page
    at ADMIN_URL. The public half went with the merge on purpose: the
    board is what the `world` app is for, and a page listing every chat
    message and every high-score row to anybody who finds the URL is a
    bigger surface than a launch wants.

    A redirect rather than a 404 because this link is in people's
    bookmarks and in this repo's own history.
    """
    return RedirectResponse(adminauth.ADMIN_URL, status_code=307)


# ------------------------------------------------------------ sign in

class Registration(BaseModel):
    name: str
    password: str
    email: str = ""
    about: str = ""
    mail_ok: bool = False


class Login(BaseModel):
    name: str
    password: str


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not 2 <= len(name) <= 24:
        raise HTTPException(status_code=400,
                            detail="A name is 2 to 24 characters.")
    # Printable, no spaces at the ends, and nothing that would make one
    # name able to impersonate another in a chat line.
    if any(ch in name for ch in "\r\n\t") or name != name.strip():
        raise HTTPException(status_code=400, detail="No line breaks in a name.")
    return name


@app.post("/api/world/register")
def register(body: Registration, request: Request) -> dict:
    _rate("register", _client_ip(request), LIMIT_REGISTER)
    name = _check_name(body.name)
    if len(body.password or "") < MIN_PASSWORD:
        raise HTTPException(status_code=400,
                            detail="A password is at least %d characters."
                                   % MIN_PASSWORD)
    # Asked first so the common case gets a clear answer; the UNIQUE index
    # is what actually decides it (see worldstore.register).
    if ws.name_taken(name):
        raise HTTPException(status_code=409,
                            detail="That name is taken. Pick another.")
    try:
        pid, token = ws.register(name, body.password, body.email,
                                 body.mail_ok,
                                 about=(body.about or "")[:MAX_ABOUT])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True, "name": name, "token": token, "id": pid}


@app.post("/api/world/login")
def login(body: Login, request: Request) -> dict:
    _rate("login", _client_ip(request), LIMIT_REGISTER * 3)
    pid = ws.check_password(body.name or "", body.password or "")
    if pid is None:
        # One message for both halves. Saying "no such user" tells a
        # stranger which names exist, which is the first half of guessing
        # a password.
        raise HTTPException(status_code=401,
                            detail="Wrong name or password.")
    token = ws.issue_token(pid)
    who = ws.whoami(token)
    return {"ok": True, "name": who["name"], "token": token}


@app.get("/api/world/me")
def me(request: Request) -> dict:
    who = _me(request)
    # THE ONLY PLACE AN E-MAIL IS EVER RETURNED, and it goes to the
    # person it belongs to — this route is `_me`, gated on their own
    # token. Everything public about somebody comes out of
    # `/person/{name}`, which names its columns for exactly this reason.
    return {"ok": True, **{k: who[k] for k in ("name", "email", "about",
                                               "mail_ok", "since")}}


@app.post("/api/world/about")
async def set_about(request: Request, text: str = "") -> dict:
    """Rewrite my own blurb. Takes the whole thing every time —
    `kv_set`'s contract, and for its reason: the last write winning is
    the only rule anybody can reason about for a field one person edits
    in one box.

    The text rides in the BODY rather than the query string, unlike
    every other piece of metadata here: this one is a paragraph with
    newlines in it, and a 2 KB percent-encoded query is a URL that
    proxies and logs start truncating. REFUSED over the cap rather
    than truncated — a blurb silently losing its last sentence is the
    upload cap's lesson in prose.
    """
    who = _me(request)
    _rate("about", _client_ip(request), LIMIT_CHAT)
    body = (await request.body()).decode("utf-8", "replace") if not text \
        else text
    if len(body) > MAX_ABOUT:
        raise HTTPException(status_code=413,
                            detail="About is %d characters at most."
                                   % MAX_ABOUT)
    ws.set_about(who["id"], body)
    return {"ok": True, "about": body.strip()}


@app.get("/api/world/person/{name}")
def person(name: str) -> dict:
    """WHO SOMEBODY IS, publicly. Open, like the board and the room —
    a name on a file and a name in the chat are already public, so
    what this adds is the sentence they wrote about themselves.

    **NO E-MAIL, EVER.** `worldstore.person` names its columns rather
    than selecting the row, so a field added to `person` tomorrow is
    private until somebody deliberately publishes it here. Somebody
    who wants their address known puts it in `about`, which they wrote
    and can delete.
    """
    who = ws.person((name or "")[:MAX_NAME])
    if who is None:
        raise HTTPException(status_code=404, detail="No such person.")
    return {"ok": True, "person": who}


@app.post("/api/world/logout")
def logout(request: Request) -> dict:
    ws.forget_token(request.headers.get("x-world-token", ""))
    return {"ok": True}


# -------------------------------------------------------------- files

@app.post("/api/world/upload")
async def upload(request: Request, name: str = "", kind: str = "file",
                 descr: str = "", app: str = "",
                 built_on: str = "") -> dict:
    """Body IS the file. Metadata is in the query string — see the header.

    `folder` means the body is a tar of one; this service never unpacks
    it, and deliberately: expanding somebody's archive server-side is how
    you get a zip-slip write outside the directory you meant. It is bytes
    in and the same bytes out, and the client that asked for it is the
    one that expands it, into a place it chose.

    `app=1` says the uploading Tulip found a `main.py` declaring a
    UIScreen and STARTED IT — a claim this service cannot check, for the
    reason above: it does not open the archive, so there is nothing here
    to read. It is a TAG on a board, not a permission on anything, so
    the honest thing is to record what was said and let the pill be
    wrong on a liar's own row. Anything absent or "0" is a no, so an
    older client saying nothing at all means the same as a file.

    `built_on` is the sender's tulip VERSION (build_info's YYYYMMDD-N),
    the same posture as `app`: recorded, never checked, absent means
    "an older client" and stays "". What it buys is the other
    direction's warning — a reader on older firmware can see an item
    was made on a newer Tulip and be offered the upgrade, instead of
    discovering it as an AttributeError in somebody else's app. Capped
    because it is a version string, not a message board.
    """
    who = _me(request)
    _rate("upload", _client_ip(request), LIMIT_UPLOAD)

    if kind not in ("file", "folder"):
        raise HTTPException(status_code=400, detail="kind is file or folder.")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Nothing was uploaded.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail="Too big - %d MB is the limit." % (MAX_UPLOAD // 1048576))

    safe = _upload_name(name)
    item_id = ws.add_item(who["id"], safe, kind, (descr or "")[:MAX_DESCR],
                          data, is_app=_flag(app),
                          built_on=(built_on or "").strip()[:20])
    worlddiscord.upload(item_id, _discord_item)
    return {"ok": True, "id": item_id, "name": safe, "bytes": len(data),
            "app": _flag(app)}


def _discord_item(item_id: int) -> tuple:
    """What worlddiscord posts for an upload, read when it is ready to
    post rather than when the file landed: the icon and the screenshot
    are later requests."""
    def blob(path):
        return path.read_bytes() if path.exists() else None
    return (ws.item(item_id), blob(ws.icon_path(item_id)),
            blob(ws.shot_path(item_id)))


@app.post("/api/world/admin/upload")
async def admin_upload(request: Request, owner: str = "", name: str = "",
                       kind: str = "file", descr: str = "", app: str = "",
                       built_on: str = "", quiet: str = "") -> dict:
    """Upload AS somebody, for the operator. The body is the file and the
    metadata is in the query string — `upload`'s own split, deliberately,
    so the two cannot drift about what a folder or an app flag means.

    WHY IT EXISTS: `admin_replace` beside it can repair an item that is
    already on the board and cannot create one, so the operator could
    fix somebody's upload but not seed, migrate or restore it. Backfills,
    moving a board between deploys, and putting back something a person
    lost are all the same missing verb.

    **THE OWNER MUST ALREADY EXIST**, and that is the one hard refusal
    here. `person_id` answers None for a name nobody has registered, and
    this route turns that into a 404 rather than creating the account —
    a board where posting can invent a person is a board where a name
    means nothing. Attributing to a REAL person is the operator acting
    for a user; attributing to an invented one is manufacturing a user.

    **AND IT IS RECORDED.** `by_admin` goes on the row, because an item
    posted under somebody's name by somebody else is otherwise
    indistinguishable from one they wrote, for ever, including to them.
    It is NOT in the public view — the whole point of the route is that
    the item belongs to the owner, and a badge saying otherwise would
    undo that — but it is in `item()` for the admin views and in the
    answer here, so the operator can always find out what they posted.
    Nothing enforces anything on it; it is a fact, kept.

    Everything else is `upload`'s: same kind check, same size cap, same
    `safe_name`, same `add_item` (so the newest-of-a-name replace works
    identically), and no rate limit, since the operator is not the
    thing that limit is aimed at.
    """
    _admin(request)
    if kind not in ("file", "folder"):
        raise HTTPException(status_code=400, detail="kind is file or folder.")
    who = ws.person_id(owner)
    if who is None:
        raise HTTPException(status_code=404,
                            detail="No such person: %s" % (owner or "(none)"))
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Nothing was uploaded.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail="Too big - %d MB is the limit." % (MAX_UPLOAD // 1048576))

    safe = _upload_name(name)
    item_id = ws.add_item(who, safe, kind, (descr or "")[:MAX_DESCR], data,
                          is_app=_flag(app),
                          built_on=(built_on or "").strip()[:20],
                          by_admin=True)
    # IT IS ANNOUNCED LIKE ANY OTHER UPLOAD, unless asked not to be. This
    # route predates the Discord feed and was simply never wired to it,
    # so an app published under the house account appeared on the board
    # and nowhere else. `quiet=1` is for the bulk case: republishing
    # every app in worldapps/ is twenty rows changing and no news.
    if not _flag(quiet):
        worlddiscord.upload(item_id, _discord_item)
    return {"ok": True, "id": item_id, "name": safe, "owner": owner,
            "bytes": len(data), "app": _flag(app), "by_admin": True}


@app.post("/api/world/admin/replace/{item_id}")
async def admin_replace(item_id: int, request: Request,
                        descr: str = "") -> dict:
    """A new payload for an EXISTING item, owner and name unchanged —
    the operator repairing a broken upload for somebody without holding
    their token. Everything else about the replace is `add_item`'s own
    (newest wins, download count carried), so this cannot drift from
    what a real re-upload does. The body is the file, `descr` optional;
    absent it the item keeps the description it had."""
    _admin(request)
    it = ws.item(item_id)
    if it is None:
        raise HTTPException(status_code=404, detail="No such item.")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Nothing was uploaded.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(
            status_code=413,
            detail="Too big - %d MB is the limit." % (MAX_UPLOAD // 1048576))
    owner = ws.item_owner(item_id)
    new_id = ws.add_item(owner, it["name"], it["kind"],
                         (descr or it["descr"])[:MAX_DESCR], data)
    return {"ok": True, "id": new_id, "name": it["name"],
            "owner": it["owner"], "bytes": len(data)}


@app.post("/api/world/item/{item_id}/icon")
async def put_icon(item_id: int, request: Request) -> dict:
    """The item's `icon.png`. Its own request so neither end holds two
    blobs, and sent by the client without asking anybody — see the
    header."""
    it = ws.item(item_id)
    if not it:
        raise HTTPException(status_code=404, detail="No such item.")
    # the operator may post a picture for an item they do not own -- an
    # admin upload has no other way to get one, and the alternative is a
    # second pair of routes duplicating the cap and the magic check
    if not _is_admin(request):
        if it["owner"] != _me(request)["name"]:
            raise HTTPException(status_code=403, detail="Not yours.")
    data = await request.body()
    if len(data) > MAX_ICON:
        raise HTTPException(status_code=413, detail="Icon too big.")
    # Checked by MAGIC, not by the name — the name is decoration here and
    # the byte prefix is the only honest answer to "is this a PNG".
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="Icons are PNG.")
    ws.set_icon(item_id, data)
    return {"ok": True}


@app.post("/api/world/admin/tag/{item_id}")
async def admin_tag(item_id: int, request: Request, app: str = "") -> dict:
    """Tag an EXISTING item, and optionally give it a screenshot.

    The backfill route, and it needs to exist because the flag is set at
    INSERT: everything uploaded before the column did not have one, and
    the only other way to give it one is to re-upload it — which needs
    the owner's token, and a board is mostly other people's work.

    `tools/world_backfill.py` is the caller. It downloads each folder,
    runs it on a real Tulip (only a Tulip can answer "is this an app",
    because only a Tulip can start one), and posts the finding back
    here. The body is the PNG, optional; the flag is in the query, the
    upload route's own split.

    ADMIN-GATED like `admin_replace` beside it, and for the same
    reason — it writes to rows this caller does not own. With no
    `TULIP2_ADMIN_TOKEN` set in the environment the route is closed
    outright rather than open, which is the direction a missing
    configuration must fail in.
    """
    _admin(request)
    it = ws.item(item_id)
    if it is None:
        raise HTTPException(status_code=404, detail="No such item.")
    ws.set_app(item_id, _flag(app))
    data = await request.body()
    if data:
        if len(data) > MAX_SHOT:
            raise HTTPException(status_code=413, detail="Screenshot too big.")
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(status_code=400, detail="Screenshots are PNG.")
        ws.set_shot(item_id, data)
    return {"ok": True, "id": item_id, "app": _flag(app),
            "shot": bool(data)}


@app.post("/api/world/item/{item_id}/shot")
async def put_shot(item_id: int, request: Request) -> dict:
    """The picture the uploading Tulip took of the app RUNNING.

    Its own request for `put_icon`'s reason — neither end ever holds two
    blobs at once — and a third one after it, so an app with an icon and
    a shot sends three bodies and never joins them.

    The same two checks as an icon and for the same reasons: a cap,
    because this is bytes off the network landing on a volume; and the
    PNG MAGIC rather than any name, because the byte prefix is the only
    honest answer to "is this a PNG" and there is no name here at all.
    """
    it = ws.item(item_id)
    if not it:
        raise HTTPException(status_code=404, detail="No such item.")
    # the operator may post a picture for an item they do not own -- an
    # admin upload has no other way to get one, and the alternative is a
    # second pair of routes duplicating the cap and the magic check
    if not _is_admin(request):
        if it["owner"] != _me(request)["name"]:
            raise HTTPException(status_code=403, detail="Not yours.")
    data = await request.body()
    if len(data) > MAX_SHOT:
        raise HTTPException(status_code=413, detail="Screenshot too big.")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="Screenshots are PNG.")
    ws.set_shot(item_id, data)
    worlddiscord.shot(item_id, _discord_item)
    return {"ok": True}


@app.get("/api/world/item/{item_id}/shot")
def get_shot(item_id: int) -> Response:
    """One shot, raw. NOT a batch like `/icons`, and that is the whole
    difference between the two: a screenful of rows needs every icon at
    once or it fills in over ten seconds, and a shot is only ever wanted
    for the ONE item somebody has opened. Sending a page of them would
    be a megabyte nobody asked for."""
    path = ws.shot_path(item_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="No screenshot.")
    return Response(content=path.read_bytes(), media_type="image/png")


@app.post("/api/world/icons")
def icons(body: dict) -> dict:
    """Every icon on one screenful, base64'd, in ONE answer.

    atlas's rule, measured there: a request per row is a list that fills
    in over ten seconds on a hotspot. An id with no icon is simply absent
    from the map rather than being an error — a board is mostly things
    that have not got one, and a caller that has to handle a miss anyway
    does not want it spelled two ways.
    """
    ids = (body or {}).get("ids") or []
    if not isinstance(ids, list) or len(ids) > MAX_ICON_BATCH:
        raise HTTPException(status_code=400, detail="Ask for fewer.")
    out = {}
    for i in ids:
        try:
            path = ws.icon_path(int(i))
        except (TypeError, ValueError):
            continue
        if path.exists():
            out[str(int(i))] = base64.b64encode(path.read_bytes()).decode()
    return {"ok": True, "icons": out}


@app.get("/api/world/mine")
def mine(name: str, request: Request) -> dict:
    """Have I already uploaded something called this?

    Asked BEFORE an upload so the client can say "this will replace your
    existing X" rather than quietly making a second one. Owner-scoped
    and token-gated: whether somebody ELSE has a `trippy` is none of the
    asker's business, and answering that would turn this into a way to
    enumerate a stranger's uploads by guessing names.
    """
    who = _me(request)
    it = ws.mine_named(who["id"], ws.safe_name(name)[:MAX_NAME])
    return {"ok": True, "item": it}


@app.get("/api/world/files")
def files(limit: int = 60, offset: int = 0, q: str = "") -> dict:
    return {"ok": True, **ws.items(limit, offset, q)}


@app.get("/api/world/item/{item_id}")
def one_item(item_id: int) -> dict:
    it = ws.item(item_id)
    if not it:
        raise HTTPException(status_code=404, detail="No such item.")
    return {"ok": True, "item": it}


@app.get("/api/world/item/{item_id}/download")
def download(item_id: int) -> Response:
    it = ws.item(item_id)
    if not it:
        raise HTTPException(status_code=404, detail="No such item.")
    path = ws.blob_path(item_id)
    if not path.exists():
        raise HTTPException(status_code=410, detail="The bytes are gone.")
    ws.count_get(item_id)
    # octet-stream ALWAYS. Serving a guessed content type is how a shared
    # file becomes a page that runs in whoever opened it — and this
    # server has no business guessing what somebody else's bytes are.
    return Response(
        content=path.read_bytes(),
        media_type="application/octet-stream",
        headers={"Content-Disposition":
                 'attachment; filename="%s"' % ws.safe_name(it["name"]),
                 "X-World-Name": ws.safe_name(it["name"]),
                 "X-World-Kind": it["kind"]})


@app.get("/api/world/item/{item_id}/icon")
def get_icon(item_id: int) -> Response:
    path = ws.icon_path(item_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="No icon.")
    return Response(content=path.read_bytes(), media_type="image/png")


@app.delete("/api/world/item/{item_id}")
def remove(item_id: int, request: Request) -> dict:
    who = _me(request)
    if not ws.delete_item(item_id, who["id"]):
        raise HTTPException(status_code=404,
                            detail="No such item of yours.")
    return {"ok": True}


# ----------------------------------------------------------------- kv
#
# The per-app key/value drawer: `kv.set("high_scores", {...})` from a
# game, keyed by the APP. The app name and the key ride in the QUERY
# STRING rather than the path, because a key is whatever a developer
# typed and starlette does not route an encoded slash through a path
# parameter — the metadata-in-the-query-string rule this API already
# has. Reads are open (a high-score table is shown before anybody signs
# in); writes take a token, which is also what makes "log in to save
# your high score" true rather than decoration.

_KV_OK = set("abcdefghijklmnopqrstuvwxyz"
             "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")


def _kv_name(s: str, what: str, cap: int) -> str:
    s = (s or "").strip()
    if not 1 <= len(s) <= cap or any(ch not in _KV_OK for ch in s):
        raise HTTPException(
            status_code=400,
            detail="A kv %s is 1-%d characters of letters, digits, _-." %
                   (what, cap))
    return s


@app.get("/api/world/kv")
def kv_get(app: str = "", k: str = "") -> dict:
    """One value back, decoded. A missing key answers `value: None`
    rather than 404 — it is the first boot of every game that keeps
    scores, and a client that must handle "nothing yet" anyway does not
    want it spelled two ways (the icons batch's rule).

    (`app` the parameter shadows `app` the FastAPI instance inside this
    function, which is fine — the decorator was resolved at module scope
    and nothing in the body wants the server object.)"""
    import json
    a = _kv_name(app, "app", 40)
    key = _kv_name(k, "key", 64)
    raw = ws.kv_get(a, key)
    return {"ok": True, "value": None if raw is None else json.loads(raw)}


@app.post("/api/world/kv")
def kv_set(request: Request, body: dict, app: str = "",
           k: str = "") -> dict:
    who = _me(request)
    _rate("kv", _client_ip(request), LIMIT_KV)
    import json
    a = _kv_name(app, "app", 40)
    key = _kv_name(k, "key", 64)
    if not isinstance(body, dict) or "value" not in body:
        raise HTTPException(status_code=400,
                            detail='The body is {"value": ...}.')
    raw = json.dumps(body["value"])
    if len(raw.encode()) > MAX_KV:
        raise HTTPException(status_code=413,
                            detail="Too big - %d KB is the limit for a "
                                   "kv value." % (MAX_KV // 1024))
    # The ceiling is on NEW keys only: rewriting high_scores forever is
    # the designed use, growing a fresh key per game played is the abuse.
    if ws.kv_get(a, key) is None and ws.kv_count(a) >= MAX_KV_KEYS:
        raise HTTPException(status_code=409,
                            detail="That app already holds %d keys."
                                   % MAX_KV_KEYS)
    was = ws.kv_get(a, key)
    ws.kv_set(a, key, raw, who["id"])
    worlddiscord.kv(a, key, was, raw, who["name"])
    return {"ok": True}


@app.get("/api/world/kv/all")
def kv_dump(limit: int = 200) -> dict:
    """Every key, newest write first — what the dashboard's kv pane
    draws. Public like the reads it aggregates: any row here is
    reachable one `GET /api/world/kv` at a time already, and the data is
    game shelves, not anybody's account."""
    import json
    out = []
    for r in ws.kv_all(limit):
        try:
            v = json.loads(r["v"])
        except ValueError:
            v = None                      # a row a bug wrote; show, don't 500
        out.append({"app": r["app"], "k": r["k"], "value": v,
                    "who": r["who"], "ts": r["ts"]})
    return {"ok": True, "kv": out}


# --------------------------------------------------------------- chat

class Said(BaseModel):
    text: str


@app.get("/api/world/chat")
def chat(since: int = 0, limit: int = 80) -> dict:
    """Polled, not pushed, and that is the right shape here.

    A websocket would save a request every few seconds and cost a
    connection this machine has to hold open through sleep, a lost
    network and a tab in the background — on a client whose `net.py` is
    deliberately non-blocking with no persistent socket at all. `since`
    makes the poll cheap: it answers with what is NEW, so a quiet room
    costs an empty list.
    """
    return {"ok": True, **ws.messages(since, limit)}


@app.post("/api/world/chat")
def say(body: Said, request: Request) -> dict:
    who = _me(request)
    _rate("chat", _client_ip(request), LIMIT_CHAT)
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Say something.")
    # Newlines collapse: the client draws this into a textgrid row, and a
    # message that can span lines can also draw itself over the room.
    text = " ".join(text.split())[:MAX_MSG]
    msg_id = ws.say(who["id"], text)
    worlddiscord.chat(who["name"], text)
    return {"ok": True, "id": msg_id}


# ====================================================================
# THE ADMIN PANEL
#
# ONE PAGE FOR THE WHOLE OF TULIP 2, and the reason it is served from
# HERE is the reason it is one page at all: an operator should type one
# password once. The world half is this service's own tables; the friend
# half is proxied below, server-side, so the browser only ever talks to
# one origin and the browser's own Basic credential gates every request
# under /admin with no JavaScript holding a secret.
#
# IT IS MOUNTED TWICE, at this service's own /admin and — through a
# Vercel rewrite in the tulipcc repo — at tulip.computer/2/admin. So
# nothing in the page may name an absolute path: admin.html computes its
# base from `location.pathname`, and every route below hangs off /admin
# so the browser's credential-scoping covers them all.
#
# WRITES ARE POST, NEVER PUT/PATCH. The CORS middleware above allows
# GET/POST/DELETE and nothing else, and while the panel is same-origin
# and does not need CORS at all, a route whose method the service's own
# policy does not list is a trap for the next caller.
# ====================================================================

import json as _json
import re
import urllib.error as _urlerror
import urllib.request as _urlreq

HERE = Path(__file__).parent

# The friend proxy's ceiling. The log is the big one — 200 rows of
# request text and a stats blob — and a generation carries whole files.
FRIEND_TIMEOUT = float(os.getenv("WORLD_FRIEND_TIMEOUT", "20"))
FRIEND_MAX = int(os.getenv("WORLD_FRIEND_MAX", str(8 * 1024 * 1024)))

# What the panel may ask friend for. AN ALLOWLIST, not a pass-through:
# this route carries the admin token, so anything reachable through it is
# reachable AS the operator. A `{path:path}` proxy would hand the panel —
# and anything that can talk to the panel — every route friend has,
# including /api/friend/generate, which spends money.
FRIEND_GET = ("log", "stats", "search", "lessons", "gen", "art", "apps")
# NO DOT IN THE CLASS, and that is the whole guard: with one, `..`
# matches — two characters, both legal — and the traversal this is
# here to stop walks straight through. Nothing friend answers to
# needs a dot in a path segment.
_FRIEND_SEG = re.compile(r"[A-Za-z0-9_-]{1,64}$")


def _page(name: str) -> str:
    try:
        return (HERE / name).read_text(encoding="utf-8")
    except OSError:
        raise HTTPException(status_code=404, detail="No admin page here")


@app.get("/admin", response_class=HTMLResponse)
@app.get("/admin/", response_class=HTMLResponse)
def admin_page(request: Request) -> str:
    _admin_page(request)
    return _page("admin.html")


@app.get("/admin/gen/{rid}", response_class=HTMLResponse)
def admin_gen_page(rid: str, request: Request) -> str:
    """One friend generation on its own page — the request, the context,
    the art, the edits or a computed diff against its parent, and the
    result. It is a PAGE rather than a pane in the table because the
    table refreshes itself and would destroy what is being read; that
    was friend's own finding and it survives the merge. `rid` is read
    client-side only."""
    _admin_page(request)
    return _page("gen.html")


# -------------------------------------------------------- friend, proxied

@app.get("/admin/api/friend/{what:path}")
def admin_friend(what: str, request: Request) -> Response:
    """GET one of friend's admin reads, as the operator.

    The panel asks this service, this service asks friend with the shared
    token, and the answer comes back verbatim. What that buys is the
    whole design: no second password, no token in the page's JavaScript,
    no CORS, and a panel that works unchanged whether it is opened at
    tulip.computer/2/admin or at this service's own /admin.
    """
    _admin_page(request)
    # `{what:path}` takes slashes, which is what `gen/12` and
    # `apps/parallax` need — and it is also the one place a string off
    # the internet is spliced into a URL this service then fetches WITH
    # THE ADMIN TOKEN ON IT. So the segments are checked rather than
    # trusted: an allowlisted head, and nothing after it that is not a
    # plain name. `..` is the specific thing that would otherwise walk
    # out of /api/friend/ and reach any route friend has.
    parts = [x for x in (what or "").strip("/").split("/") if x]
    if not parts or parts[0] not in FRIEND_GET or \
            any(not _FRIEND_SEG.match(x) for x in parts):
        raise HTTPException(status_code=404, detail="Not proxied")
    what = "/".join(parts)
    qs = request.url.query
    url = "%s/api/friend/%s%s" % (FRIEND_URL.rstrip("/"), what,
                                  ("?" + qs) if qs else "")
    req = _urlreq.Request(url, headers={
        "X-Admin-Token": adminauth.token(ADMIN_ENV_FALLBACK),
        "Accept": "application/json",
    })
    try:
        with _urlreq.urlopen(req, timeout=FRIEND_TIMEOUT) as r:
            body = r.read(FRIEND_MAX + 1)
            code = r.status
    except _urlerror.HTTPError as e:
        # friend's own answer, passed through — a 404 for a generation
        # that is not there should read as a 404 here too, rather than as
        # "the proxy broke".
        body, code = e.read(FRIEND_MAX + 1), e.code
    except Exception as exc:              # noqa: BLE001
        # It is a DIFFERENT SERVICE and it can be asleep, redeploying or
        # gone. 502 with the reason, because "the friend tab is empty"
        # and "friend is down" must not look the same.
        raise HTTPException(status_code=502,
                            detail="friend did not answer: %s" % exc)
    if len(body) > FRIEND_MAX:
        raise HTTPException(status_code=502, detail="friend answered too much")
    return Response(content=body, status_code=code,
                    media_type="application/json")


# ------------------------------------------------------------ the world

@app.get("/admin/api/world/overview")
def admin_overview(request: Request) -> dict:
    _admin_page(request)
    return {"store": ws.stats(), "friend": FRIEND_URL,
            "max_upload": MAX_UPLOAD}


@app.get("/admin/api/world/people")
def admin_people(request: Request, limit: int = 500) -> dict:
    _admin_page(request)
    return {"people": ws.people(limit)}


@app.post("/admin/api/world/person/{person_id}")
async def admin_person_edit(person_id: int, request: Request) -> dict:
    """Edit an account: name, e-mail, blurb, mail_ok. Only what is sent.

    ONLY WHAT IS SENT, which is why the body is read as a raw dict rather
    than a pydantic model with defaults: a model would turn "the panel
    did not mention `about`" into "set `about` to empty", and a blurb
    somebody wrote would disappear because an unrelated field was
    edited.
    """
    _admin_page(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected an object")
    fields = {k: body[k] for k in ("name", "email", "about", "mail_ok")
              if k in body}
    if "about" in fields:
        fields["about"] = str(fields["about"] or "")[:MAX_ABOUT]
    try:
        ok = ws.set_person(person_id, **fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=404, detail="No such person")
    return {"ok": True}


@app.delete("/admin/api/world/person/{person_id}")
def admin_person_delete(person_id: int, request: Request) -> dict:
    """Delete the account and its sign-ins. Their files and messages
    STAY — see worldstore.delete_person — so the answer says how many
    were left behind and the panel says so out loud."""
    _admin_page(request)
    gone = ws.delete_person(person_id)
    if not gone:
        raise HTTPException(status_code=404, detail="No such person")
    return {"ok": True, **gone}


@app.get("/admin/api/world/items")
def admin_items(request: Request, limit: int = 200, q: str = "") -> dict:
    _admin_page(request)
    return ws.items(limit=limit, q=q)


@app.post("/admin/api/world/item/{item_id}")
async def admin_item_edit(item_id: int, request: Request) -> dict:
    _admin_page(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected an object")
    fields = {k: body[k] for k in ("name", "descr", "is_app") if k in body}
    if "descr" in fields:
        fields["descr"] = str(fields["descr"] or "")[:MAX_DESCR]
    if "name" in fields and not ws.safe_name(str(fields["name"] or "")):
        raise HTTPException(status_code=400, detail="That is not a name.")
    if not ws.set_item(item_id, **fields):
        raise HTTPException(status_code=404, detail="No such item")
    return {"ok": True}


@app.delete("/admin/api/world/item/{item_id}")
def admin_item_delete(item_id: int, request: Request) -> dict:
    """Off the board and off the DISK — the blob, the icon and the shot
    go with the row. It is the operator's delete, so it does not care
    whose it is, and it works on an item whose owner's account is gone."""
    _admin_page(request)
    if not ws.admin_delete_item(item_id):
        raise HTTPException(status_code=404, detail="No such item")
    return {"ok": True}


@app.get("/admin/api/world/chat")
def admin_chat(request: Request, limit: int = 200) -> dict:
    _admin_page(request)
    return ws.messages(0, limit)


@app.post("/admin/api/world/msg/{msg_id}")
async def admin_msg_edit(msg_id: int, request: Request) -> dict:
    _admin_page(request)
    body = await request.json()
    text = " ".join(str((body or {}).get("text") or "").split())[:MAX_MSG]
    if not text:
        raise HTTPException(status_code=400, detail="Say something.")
    if not ws.set_msg(msg_id, text):
        raise HTTPException(status_code=404, detail="No such message")
    return {"ok": True}


@app.delete("/admin/api/world/msg/{msg_id}")
def admin_msg_delete(msg_id: int, request: Request) -> dict:
    _admin_page(request)
    if not ws.delete_msg(msg_id):
        raise HTTPException(status_code=404, detail="No such message")
    return {"ok": True}


@app.get("/admin/api/world/kv")
def admin_kv(request: Request, limit: int = 500) -> dict:
    _admin_page(request)
    return {"kv": ws.kv_all(limit)}


@app.post("/admin/api/world/kv")
async def admin_kv_set(request: Request) -> dict:
    """Write one shelf row, as the operator.

    The value is CHECKED as JSON and stored as text — `kv_set`'s own
    posture, the blobs' posture: this service never acts on the content,
    but a row that is not JSON is a row every reader will throw on, and
    the panel is exactly where that would be introduced by hand.
    """
    _admin_page(request)
    body = await request.json()
    app_name = _kv_name(str((body or {}).get("app") or ""), "An app name",
                        MAX_NAME)
    key = _kv_name(str((body or {}).get("k") or ""), "A key", MAX_NAME)
    raw = str((body or {}).get("v") or "")
    if len(raw) > MAX_KV:
        raise HTTPException(status_code=413,
                            detail="A value is at most %d bytes." % MAX_KV)
    try:
        _json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Not JSON: %s" % exc)
    # `who` is None: the operator is not a player, and writing their own
    # id into a high-score row's audit column would be a lie about who
    # scored. The row simply has no last writer until a game rewrites it.
    ws.kv_set(app_name, key, raw, None)
    return {"ok": True}


@app.delete("/admin/api/world/kv")
def admin_kv_delete(request: Request, app: str = "", k: str = "") -> dict:
    _admin_page(request)
    if not ws.kv_delete(app, k):
        raise HTTPException(status_code=404, detail="No such key")
    return {"ok": True}


# The item's own bytes, through the panel's origin. They exist publicly
# too (/api/world/item/{id}/...), but the panel may be mounted on a
# domain where only /admin is proxied here, so an absolute URL to this
# service would be the one thing on the page that knows where it is.
# Everything hangs off /admin; nothing in admin.html names a host.
#
# THE DOWNLOAD DOES NOT COUNT. The public route increments `gets`,
# because a download there is somebody taking a copy; an operator
# checking what a row actually contains is not, and a panel that
# inflated the number on the screen it displays it on would be lying
# about its own data.
@app.get("/admin/api/world/item/{item_id}/icon")
def admin_icon(item_id: int, request: Request) -> Response:
    _admin_page(request)
    return get_icon(item_id)


@app.get("/admin/api/world/item/{item_id}/shot")
def admin_shot(item_id: int, request: Request) -> Response:
    _admin_page(request)
    return get_shot(item_id)


@app.get("/admin/api/world/item/{item_id}/download")
def admin_download(item_id: int, request: Request) -> Response:
    _admin_page(request)
    it = ws.item(item_id)
    if not it:
        raise HTTPException(status_code=404, detail="No such item.")
    path = ws.blob_path(item_id)
    if not path.exists():
        raise HTTPException(status_code=410, detail="The bytes are gone.")
    return Response(
        content=path.read_bytes(),
        media_type="application/octet-stream",
        headers={"Content-Disposition":
                 'attachment; filename="%s"' % ws.safe_name(it["name"])})
