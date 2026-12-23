"""TULIP WORLD, from this side of the wire.

The client half of `server/world_api.py`: signing in, the file board, and
the room. `apps/world.py` draws it and tulip.py binds a `world` object so
the prompt can use it directly — this module is the part that knows the
protocol, and it draws nothing.

**EVERY CALL RETURNS AT ONCE.** `net.py` is non-blocking because nothing
here may sit in a socket — an app that waits is an app whose frame never
returns, and on web it would stop the tab painting entirely. So each of
these starts a request and hands you back the `net.Request`; pass
`done=` to be called when it lands, exactly as friend does. The REPL
face in tulip.py is the same thing with a `print` for a callback, which
is why `world.download(3)` answers a second later rather than blocking
the prompt.

**THE TOKEN LIVES IN PREFS**, not in appdata. appdata is keyed per app
and this is not one app's business: the prompt uses it, the app uses it,
and anything else that grows here will too. It is the machine's
credential the way the wifi password is, so it sits beside it in
`tulip_settings.py` — which also means `edit("tulip_settings.py")` shows
you a token you can delete, and deleting it is exactly what signing out
means.

**A FOLDER IS A TAR, AND THIS MODULE CARRIES ITS OWN.** micropython-lib
has `tarfile`, but `make mac` freezes nothing (apps/ and python/ are real
directories on sys.path), so a frozen require would give the device and
the browser a module the desktop has not got — the "worked on the mac"
split this repo has been bitten by before. ustar is 512-byte headers and
octal fields; ~120 lines here buys the same behaviour on all three
targets and puts the guard below where it can be read.

**UNTAR REFUSES TO WRITE OUTSIDE WHERE IT WAS POINTED.** Every member
name is resolved against the destination and dropped if it escapes —
`../`, an absolute path, or a name that walks up further than it came
down. The server never opens an archive precisely so that this decision
is made once, here, by the machine that chose the destination. It is the
same rule as `safe_name` on the server and it is the more important half:
this is the end that actually writes files.
"""

import os
import sys

import net
import prefs

SERVER = "https://tulip-world-production.up.railway.app"

# A download is bytes over somebody's hotspot and an upload is worse, so
# neither gets net.py's 15 s default. See net.py's note on why that
# number is a default and not a limit.
SLOW_MS = 60000

BLOCK = 512                    # ustar's, and not negotiable


# ------------------------------------------------------------ plumbing

def _q(s):
    """Percent-encode for a query string, UTF-8 and all.

    Deliberately not friend.py's `_q`: that one does `"%%%02X" % ord(ch)`,
    which is right for ASCII and produces `%1F600` — five hex digits and
    not a byte — for anything outside it. A description is prose somebody
    typed, so it WILL contain a curly quote sooner or later. Encoding the
    UTF-8 bytes is the only form a server can decode.
    """
    safe = ("abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~")
    out = []
    for b in str(s).encode():
        c = chr(b)
        out.append(c if c in safe else "%%%02X" % b)
    return "".join(out)


def token():
    return prefs.get("world_token", "") or ""


def whoami():
    return prefs.get("world_name", "") or ""


def signed_in():
    return bool(token())


def _auth(extra=None):
    h = {"X-World-Token": token()}
    if extra:
        h.update(extra)
    return h


def _json(r):
    """A landed request as a dict, or None. Never raises on a bad body.

    A server that 500s behind a proxy answers with HTML, and a client
    that assumes JSON turns that into a traceback in whoever's frame
    loop was polling. The caller checks `r.ok` and reads `.error`.

    NOTE `r.json()` — net.py has `.text` and `.ok` as PROPERTIES and
    `.json` as a method, so the attribute form silently hands back a
    bound object and the failure lands wherever you first used it as a
    dict. Everything else in the tree calls it, and so does this.
    """
    try:
        return r.json()
    except Exception:
        return None


def why(r):
    """A sentence for a failed request, from wherever the reason is."""
    if r.error:
        return str(r.error)
    d = _json(r)
    if isinstance(d, dict) and d.get("detail"):
        return str(d["detail"])
    return "status %s" % r.status


# -------------------------------------------------------------- signing in

def register(name, password, email="", mail_ok=False,
             about="", done=None):
    """Make an account. On success the token is saved before `done` runs,
    so a callback can go straight on to use it."""
    def landed(r):
        d = _json(r)
        if r.ok and d and d.get("token"):
            _remember(d["token"], d.get("name", name))
        if done:
            done(r)
    import json
    return net.post(SERVER + "/api/world/register",
                    body=json.dumps({"name": name, "password": password,
                                     "email": email, "mail_ok": mail_ok,
                                     "about": about}),
                    headers={"Content-Type": "application/json"},
                    done=landed, timeout_ms=SLOW_MS)


def login(name, password, done=None):
    def landed(r):
        d = _json(r)
        if r.ok and d and d.get("token"):
            _remember(d["token"], d.get("name", name))
        if done:
            done(r)
    import json
    return net.post(SERVER + "/api/world/login",
                    body=json.dumps({"name": name, "password": password}),
                    headers={"Content-Type": "application/json"},
                    done=landed, timeout_ms=SLOW_MS)


def _remember(tok, name):
    prefs.set("world_token", tok)
    prefs.set("world_name", name)
    prefs.save()


def logout():
    """Forget the token here AND at the server, in that order.

    Here first: if the network is down, the machine still forgets, which
    is what somebody handing their Tulip to a friend actually meant. The
    server call is best-effort tidying of a token that is already gone.
    """
    tok = token()
    prefs.set("world_token", "")
    prefs.set("world_name", "")
    prefs.save()
    if tok:
        net.post(SERVER + "/api/world/logout", body=b"",
                 headers={"X-World-Token": tok})


# ------------------------------------------------------------- the board

def files(limit=60, offset=0, q="", done=None):
    return net.get("%s/api/world/files?limit=%d&offset=%d&q=%s"
                   % (SERVER, limit, offset, _q(q)), done=done)


def item(item_id, done=None):
    return net.get("%s/api/world/item/%d" % (SERVER, int(item_id)), done=done)


def icon_url(item_id):
    return "%s/api/world/item/%d/icon" % (SERVER, int(item_id))


def icons(ids, done=None):
    """Every icon for a screenful, base64'd, in ONE request.

    atlas's rule and atlas's measurement: a request per row fills a list
    in over ten seconds on a hotspot. The answer is `{"12": "<b64>"}` —
    keys are STRINGS, because they came through JSON — and an id with no
    icon is simply absent rather than being an error.
    """
    import json
    return net.post(SERVER + "/api/world/icons",
                    body=json.dumps({"ids": [int(i) for i in ids]}),
                    headers={"Content-Type": "application/json"}, done=done)


def mine(name, done=None):
    """My own item of that name, or None -- what the app asks before it
    uploads, so it can offer to replace rather than duplicate."""
    return net.get("%s/api/world/mine?name=%s" % (SERVER, _q(name)),
                   headers=_auth(), done=done)


MAX_ABOUT = 2048


def me(done=None):
    """My own account — name, e-mail, about. Token-gated, and the ONLY
    route that ever answers with an e-mail: it is going to the person it
    belongs to. Everything public about anybody comes from `person()`."""
    return net.get(SERVER + "/api/world/me", headers=_auth(), done=done)


def set_about(text, done=None):
    """Rewrite my public blurb. The whole thing every time — the last
    write wins, which is the only rule anybody can reason about for a
    field one person edits in one box.

    In the BODY, not the query string, unlike every other piece of
    metadata this client sends: it is a paragraph with newlines in it,
    and 2 KB percent-encoded is a URL proxies and logs start cutting.
    """
    return net.post(SERVER + "/api/world/about",
                    body=(text or "")[:MAX_ABOUT], headers=_auth(),
                    done=done, timeout_ms=SLOW_MS)


def person(name, done=None):
    """Who somebody is, publicly: name, about, when they joined, how
    many things they have put up. NEVER an e-mail — the server names
    its columns rather than handing back the row, so this cannot start
    carrying one by accident."""
    return net.get("%s/api/world/person/%s" % (SERVER, _q(name)), done=done)


def fetch(item_id, done=None, dest=None, size=None, kind="file"):
    """The raw bytes, STAGED SOMEWHERE A CRASH CANNOT WRECK THE DRAWER.

    `dest` is the directory the item will land in (None for the working
    directory); `size`, if the caller knows it off the listing, lets a
    small item stay in memory. net deletes a temp on any failure;
    `save()` consumes it on success.

    **WHERE THE BODY WAITS IS THE WHOLE DESIGN, and the drawer is last.**
    The first cut streamed into `<dest>/.wdl.part` — on a board with no
    `dest`, the ROOT of the internal flash — and that turned every
    download into a long run of rewrites of the root directory sector
    and the FAT. On raw flash a sector write is an erase and then a
    program, so a reset between the two leaves 4 KiB of 0xFF. A World
    download is exactly the sustained wifi receive that trips
    esp_hosted's SDIO reset (CLAUDE.md, "TULIP WORLD"), and on
    2026-09-22 it did so twice in an hour on the P4X, each time mid-
    download and each time taking the whole root directory with it:
    tulip_settings.py, every app, 128 entries of 0xFF.

    So, in order:

    - **the SD card, when one is mounted.** Big bodies belong there
      (the 9.5 MB item that could not be assembled in RAM), and a card
      has its own controller doing its own power-loss handling, which
      raw flash under FatFS has not.
    - **memory, when there is no card and the item is small** — a body
      in RAM is nothing on any disk until `save()` writes it once.
    - **the destination itself**, only when neither answer exists.

    The drawer is then written in one short burst at the end — a
    rename where the stage shares its filesystem, a chunked copy or an
    untar where it does not — rather than for the whole download.
    """
    # REFUSED BEFORE A BYTE MOVES when the disks cannot hold it -- see
    # room_for(). Answered through `done` like any failure, so every
    # caller's why(r) line says it.
    short = room_for(size, kind, dest)
    if short:
        if done:
            done(_Refused(short))
        return None
    url = "%s/api/world/item/%d/download" % (SERVER, int(item_id))
    stage = _stage_dir(dest, size)
    if stage is None:
        return net.get(url, done=done, timeout_ms=SLOW_MS)
    return net.get(url, done=done, timeout_ms=SLOW_MS,
                   into=stage.rstrip("/") + "/.wdl.part")


# Bodies at most this big stay in memory when there is no card. The
# ceiling is the one-allocation join at the end of net's in-memory
# path, which is what failed at 9.5 MB; 2 MB is far inside it.
RAM_STAGE_MAX = 2 * 1024 * 1024


def _card():
    """The mounted SD card's directory, or None."""
    try:
        import sd
        p = sd.path()
    except Exception:      # noqa: BLE001 — no card module, no card
        return None
    return p or None


def _stage_dir(dest, size):
    """Where fetch() puts a body: a directory, or None for memory."""
    card = _card()
    if card:
        return card
    if net.WEB or (size is not None and size <= RAM_STAGE_MAX):
        return None
    return dest if dest else "."


# FREE SPACE, CHECKED BEFORE A DOWNLOAD STARTS. A download that runs a
# disk out fails at the far end of a minute of wifi, half-written -- and
# on the internal flash it takes the room settings need to save with it
# (prefs.save catches its own error, so a full drawer is a machine that
# quietly stops remembering). So the drawer is never filled past
# FLASH_RESERVE: on hardware the flash is for settings and small things,
# and the card is where programs belong.
FLASH_RESERVE = 512 * 1024
HARDWARE = sys.platform == "esp32"
_statvfs = os.statvfs      # the seam a test replaces (os is immutable)


def _volume(path):
    """"card" if `path` is on the mounted SD card, else "flash" (the
    drawer's filesystem -- the host's disk on a desktop)."""
    card = _card()
    if not card:
        return "flash"
    if not path.startswith("/"):
        try:
            path = os.getcwd().rstrip("/") + "/" + path
        except OSError:
            return "flash"
    card = card.rstrip("/")
    return "card" if path == card or path.startswith(card + "/") else "flash"


def _free(path):
    """Bytes free on `path`'s filesystem, or None when it cannot say."""
    try:
        s = _statvfs(path)
    except (OSError, AttributeError):
        return None
    return s[0] * s[3]


def _mb(n):
    return "%d.%d MB" % (n // 1048576, (n % 1048576) * 10 // 1048576)


def room_for(size, kind="file", dest=None):
    """None when a `size`-byte download of `kind` fits, else a sentence.

    Counts what fetch() and save() will actually hold, per filesystem:
    the body wherever it is staged (the card when one is mounted, memory
    for a small one with no card, else the destination), plus what
    lands in the destination. A FILE staged beside its target is one
    rename, so one copy; a FOLDER is untarred while the archive is still
    on the disk, so a card that is both stage and destination holds it
    twice. Five percent and 64 KB of slack for cluster rounding and the
    tar headers. An unknown size, the web build (IndexedDB has no
    statvfs worth asking) and a filesystem that will not say all pass:
    the check can refuse a download, never invent a reason to."""
    if not size or net.WEB:
        return None
    body = size + size // 20 + 65536
    target = dest or "."
    stage = _stage_dir(dest, size)
    need = {}                  # volume -> [a path on it, bytes]

    def add(path, n):
        v = _volume(path)
        if v in need:
            need[v][1] += n
        else:
            need[v] = [path, n]
    add(target, body)
    if stage is not None and (kind == "folder"
                              or _volume(stage) != _volume(target)):
        add(stage, body)
    for v in ("card", "flash"):
        if v not in need:
            continue
        path, n = need[v]
        free = _free(path)
        if free is None:
            continue
        keep = FLASH_RESERVE if v == "flash" else 0
        if n + keep > free:
            where = ("the SD card" if v == "card" else
                     "the internal flash" if HARDWARE else "the disk")
            return "not enough room on %s: needs %s, %s free" % (
                where, _mb(n + keep), _mb(max(0, free)))
    return None


def shot_url(item_id):
    return "%s/api/world/item/%d/shot" % (SERVER, int(item_id))


def shot(item_id, done=None):
    """The item's screenshot, raw PNG bytes in `r.data`.

    ONE AT A TIME, unlike `icons()`. A screenful of rows needs every
    icon at once or the list fills in over ten seconds; a shot is only
    ever wanted for the item somebody has actually opened, and a page of
    them would be a megabyte nobody asked for. So this is a plain GET of
    the PNG rather than a base64 batch — no JSON, no decode, and
    `surfer.image(r.data)` takes the body as it stands.
    """
    return net.get(shot_url(item_id), done=done, timeout_ms=SLOW_MS)


def bad_name(name):
    """Why a NEW item may not wear this name — a sentence, or None.

    The server refuses it too (its `_upload_name`, the authority); this
    is the fail-fast half, MAX_ABOUT's lesson: a 6 MB folder tarred and
    shipped over a hotspot to be refused by a query-string check is a
    round trip the client could have skipped. It is also what the world
    app asks BEFORE the confirm and the screenshot run, so a doomed
    upload dies before the screen is taken away for its picture.

    Spaces only, matching the server exactly: an app's item name is
    also its kv high-score shelf, and the shelf's charset has no space
    in it — so a spaced name is a game whose scores never land and the
    games tab never lists, which failed silently at game over on
    somebody ELSE's machine."""
    if " " in (name or ""):
        return "no spaces in a name - use - or _ instead"
    return None


class _Refused:
    """A request that never left: the client-side refusal, shaped like
    a landed net response so every caller's `r.ok` / `why(r)` path
    reads it unchanged — the world app's `unote(why(r))` line included.
    """
    ok = False
    status = 0

    def __init__(self, error):
        self.error = error

    def json(self):
        return None


def _payload(path, name=None):
    """What goes on the wire for a file or a folder: (bytes, kind, name,
    icon). ONE implementation, because `upload` and `upload_as` differ
    only in who they are attributed to and which credential opens the
    door — everything about what a folder IS has to be the same, or the
    two start disagreeing about whether an icon rides along.

    THE ARCHIVE IS ROOTED AT THE SHOWN NAME, never the folder's own
    basename. `untar` strips a leading segment equal to its DESTINATION,
    and `save()` names the destination after the ITEM — so an archive
    rooted at the basename only lines up while the two names agree, and
    a folder `towers` uploaded as "WIP tower defense" expanded to
    `WIP tower defense/towers/main.py`: the exact dead-app nesting the
    strip was added to fix, back through the other door. Through
    `safe_name` because that is what save() will actually call the
    folder on the way back down."""
    kind = "folder" if _isdir(path) else "file"
    shown = name or path.rstrip("/").split("/")[-1]
    data = (tar_dir(path, root=safe_name(shown)) if kind == "folder"
            else _read(path))
    icon = _icon_bytes(path)
    return data, kind, shown, icon


def upload(path, descr="", name=None, done=None, is_app=False, shot=None):
    """Send a file or a whole folder. Returns the in-flight request.

    A folder is tarred HERE and sent as one blob — see the header. The
    whole thing is read into memory because `net.py` has no streaming
    body, which is the real ceiling on what can be sent from a device
    and the reason the server's cap is where it is.

    THE FOLDER'S OWN `icon.png` GOES WITH IT, and nobody is asked. There
    used to be a `picture...` button at upload time taking any PNG at
    all, which is two mistakes: it made somebody choose a picture for a
    thing that already has one, and it let the board disagree with the
    launcher about what an app looks like. An app's icon is
    `<app>/icon.png` — the one place `appicon` looks — so that is the
    file, and a folder without one simply has no picture on the board.

    It rides on a SECOND request because one blob per request is this
    protocol's rule, and it goes FIRST — the caller's `done` waits for
    it. Calling back the moment the tar landed would have the app
    refresh its list before the icon existed, so the row you just
    uploaded would be the one row without a picture until the next
    refresh. A failure there is reported by nobody and undoes nothing:
    the upload has already landed and is the thing that mattered.

    **`is_app` AND `shot` ARE THE CALLER'S FINDINGS, NOT THIS
    FUNCTION'S.** Working out whether a folder is an app means RUNNING
    it (`appshot`), which needs a screen and a frame loop — and this
    module is the protocol, driven from `tools/world_drive.py` with
    neither. So the machinery stays with whoever has a machine and what
    arrives here is an answer: a flag for the query string and a PNG for
    a third request. `upload(path)` with neither still works and means
    "I did not look", which is what the prompt did before any of this
    and what an older caller does today.
    """
    bad = bad_name(name or path.rstrip("/").split("/")[-1])
    if bad:
        if done:
            done(_Refused(bad))
        return None
    data, kind, shown, icon = _payload(path, name)
    pic = shot if _png_ok(shot, MAX_SHOT) else None
    built = built_on()

    def landed(r):
        item_id = (_json(r) or {}).get("id") if r.ok else None
        if not item_id:
            return done(r) if done else None
        # ONE BLOB PER REQUEST, IN ORDER, AND THE CALLER'S `done` IS ON
        # THE END OF THE CHAIN. Firing both extras at once would have
        # two bodies in the air from a machine that had to be careful
        # about holding one, and would race the caller's refresh — the
        # row would appear with whichever landed first.
        rest = [(u, b) for u, b in (("icon", icon), ("shot", pic))
                if b is not None]

        def next_one(_prev=None):
            if not rest:
                return done(r) if done else None
            what, body = rest.pop(0)
            net.post("%s/api/world/item/%d/%s" % (SERVER, int(item_id), what),
                     body=body, headers=_auth(), timeout_ms=SLOW_MS,
                     done=next_one)
        next_one()

    return net.post("%s/api/world/upload?name=%s&kind=%s&descr=%s&app=%d"
                    "&built_on=%s"
                    % (SERVER, _q(shown), kind, _q(descr),
                       1 if is_app else 0, _q(built)),
                    body=data, headers=_auth(), done=landed,
                    timeout_ms=SLOW_MS)


def upload_as(owner, path, descr="", name=None, done=None, is_app=False,
              shot=None, admin_token=""):
    """Upload on somebody's behalf, with the OPERATOR's key.

    The whole of `upload` except who it is attributed to and which
    credential opens the door: `X-Admin-Token` instead of the signed-in
    person's, and an `owner` the server resolves to a real account. This
    is the operator seeding, restoring or migrating a board — the verb
    `admin_replace` was missing, since that one can only repair a row
    that already exists.

    THE SERVER REFUSES AN OWNER NOBODY HAS REGISTERED (404) rather than
    creating the account, and marks the row `by_admin` so what the
    operator posted can always be found again. Neither is negotiable
    here: this call cannot invent a person and cannot post untraceably,
    which is what keeps "upload as anyone" an operator tool rather than
    a way to put words in somebody's mouth.

    The token is an ARGUMENT and never a pref. `world_token` is this
    machine's own credential and belongs in the settings file beside the
    wifi password; the admin key belongs to a deploy, lives in its
    environment, and must not be written to a user's disk by a client
    that happens to have been handed it.
    """
    if not admin_token:
        raise ValueError("upload_as needs the admin token")
    bad = bad_name(name or path.rstrip("/").split("/")[-1])
    if bad:
        if done:
            done(_Refused(bad))
        return None
    data, kind, shown, icon = _payload(path, name)
    hdr = {"X-Admin-Token": admin_token}

    def landed(r):
        item_id = (_json(r) or {}).get("id") if r.ok else None
        if not item_id:
            return done(r) if done else None
        rest = [(u, b) for u, b in (("icon", icon),
                                    ("shot", _png_ok(shot, MAX_SHOT)
                                     and shot or None))
                if b is not None]

        def next_one(_prev=None):
            if not rest:
                return done(r) if done else None
            what, body = rest.pop(0)
            net.post("%s/api/world/item/%d/%s" % (SERVER, int(item_id), what),
                     body=body, headers=hdr, timeout_ms=SLOW_MS,
                     done=next_one)
        next_one()

    return net.post("%s/api/world/admin/upload?owner=%s&name=%s&kind=%s"
                    "&descr=%s&app=%d&built_on=%s"
                    % (SERVER, _q(owner), _q(shown), kind, _q(descr),
                       1 if is_app else 0, _q(built_on())),
                    body=data, headers=hdr, done=landed, timeout_ms=SLOW_MS)


def built_on():
    """This machine's VERSION for the upload tag, or "".

    build_info is a GENERATED module — frozen on device and web, on
    sys.path from build/gen on the desktop — and a checkout that never
    ran a build has not got one, which includes the headless drivers
    that import this module. An upload from such a machine says nothing,
    exactly like a client from before the field. The `+` a dirty tree
    earns rides along: a dev build's uploads should not claim a version
    everybody has.
    """
    try:
        import build_info
        return getattr(build_info, "VERSION", None) or ""
    except ImportError:
        return ""


# The server's own caps are 512 KB and 1 MB; these are here so a 4 MB
# "icon" fails at home rather than after being uploaded.
MAX_ICON = 512 * 1024
MAX_SHOT = 1024 * 1024

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png_ok(data, cap):
    """Is this a PNG small enough to send? The server's own two checks,
    applied here as well — the magic bytes and the cap — because a 400
    arriving a round trip later is a poor way to learn something both
    ends can see. Magic rather than a name: the shot has no name at all,
    and `icon.png` that is really a JPEG is a name that lies."""
    return bool(data) and len(data) <= cap and data.startswith(PNG_MAGIC)


def _icon_bytes(path):
    """An app's own icon, or None: `<folder>/icon.png`, or for an
    exclusive app the one built into the .tx file."""
    if not _isdir(path):
        if not path.lower().endswith(".tx"):
            return None
        import exclusive
        data = exclusive.icon(path)
        return data if _png_ok(data, MAX_ICON) else None
    try:
        data = _read(path.rstrip("/") + "/icon.png")
    except OSError:
        return None
    return data if _png_ok(data, MAX_ICON) else None


def remove(item_id, done=None):
    return net.Request("DELETE",
                       "%s/api/world/item/%d" % (SERVER, int(item_id)),
                       headers=_auth(), done=done)


def save(r, name, kind="file", replace=False, dest=None):
    """Write a landed download — to the current directory, or under
    `dest` (a directory: the world app passes the SD card here when its
    toggle says so; internal flash is small and a card is where big
    things belong).

    -> (ok, message). Refuses rather than clobbering unless `replace`,
    because the one thing a file board must never do is quietly replace
    something you made with something a stranger uploaded.
    """
    name = safe_name(name)
    target = (dest.rstrip("/") + "/" + name) if dest else name
    where = (" on " + dest.rstrip("/")) if dest else ""
    src = r.into if getattr(r, "into", None) else r.data
    if kind == "folder":
        if _exists(target) and not replace:
            _discard(r)
            return False, "%s/ is already there" % name
        n = untar(src, target)
        _discard(r)
        _durable()
        return True, "expanded %s/%s — %d file%s" % (name, where, n,
                                                     "" if n == 1 else "s")
    if _exists(target) and not replace:
        _discard(r)
        return False, "%s is already there" % name
    if isinstance(src, str):
        # streamed to a temp beside the target (fetch's doing): one
        # RENAME, no second copy of a file that was too big to hold
        try:
            os.remove(target)       # FAT's rename refuses to overwrite
        except OSError:
            pass
        try:
            os.rename(src, target)
        except OSError:
            # staged on another filesystem (the card, for a flash
            # target): rename cannot cross one, so copy and drop
            import fs
            fs._copy(src, target)
            _discard(r)
        _durable()
        return True, "saved %s%s" % (name, where)
    with open(target, "wb") as f:
        f.write(src)
    _durable()
    return True, "saved %s%s (%d bytes)" % (name, where, len(src))


def _durable():
    """Make what was just written survive the tab being closed.

    A no-op on a laptop and a real flush to IndexedDB in a browser,
    where a folder written one frame and a tab closed the next simply
    never existed. tulip.py syncs on a 120-frame divider anyway, so this
    is about the two seconds in between — and downloading something and
    then closing the tab is a perfectly ordinary way to end a session.
    appdata.save takes the same care with a few hundred bytes.
    """
    try:
        import fs
        fs.sync()
    except Exception:      # noqa: BLE001 — a sync is best effort
        pass


def _discard(r):
    """Drop a download's temp file, if the body arrived as one."""
    p = getattr(r, "into", None)
    if p:
        try:
            os.remove(p)
        except OSError:
            pass


# ----------------------------------------------------------------- kv
#
# The per-app key/value drawer — a game's high-score table. Apps do not
# call these: `self.ui.kv_get("high_scores", done=...)` on their screen
# supplies the app name for them, which is the whole of "only the
# calling app reaches its own keys" and also what keeps the namespacing
# an implementation detail. These two are the protocol underneath, plus
# the prompt's way in.
#
# **THEY NEVER LAG AND NEVER RAISE.** Both return at once (net.py's
# rule) and both FAIL FAST where the answer is already knowable: a
# device whose radio is not associated gets its callback immediately
# with NOT_CONNECTED, before any socket is touched — a game over screen
# must not stall on a machine that is simply offline. Where the host
# owns the networking (desktop, web) there is nothing to ask, so a dead
# link is discovered by the request failing and reported the same way.

NOT_CONNECTED = "not connected"


def _offline():
    """Knowably offline, right now, without blocking. Only the device
    can answer yes — a desktop or a browser is the host's network and
    the request itself is the only probe there is."""
    try:
        import wifi
        return wifi.supported() and not wifi.connected()
    except ImportError:
        return False


def kv_get(app, key, done=None):
    """One value back: `done(value, err)`. `value` is whatever was last
    set (None for a key nobody has written), `err` is None or a short
    sentence — NOT_CONNECTED when the machine is offline."""
    if _offline():
        if done:
            done(None, NOT_CONNECTED)
        return None

    def landed(r):
        if not done:
            return
        if not r.ok:
            return done(None, NOT_CONNECTED if r.error else why(r))
        d = _json(r)
        if not isinstance(d, dict):
            return done(None, "bad answer")
        done(d.get("value"), None)
    return net.get("%s/api/world/kv?app=%s&k=%s"
                   % (SERVER, _q(app), _q(key)), done=landed)


def kv_all(limit=200, done=None):
    """Every key on the shelf, newest write first: `done(rows, err)`,
    rows a list of `{app, k, value, who, ts}` dicts, err None or a
    short sentence — NOT_CONNECTED when the machine is knowably
    offline, before any socket is touched (kv_get's contract).

    The games tab's one question — which apps keep a `high_scores`
    table, what is in each, and WHEN it was last written — answered in
    one request rather than a kv_get per game, and already in the order
    the tab draws (`ts` is stamped by the server on every write, so
    newest-first IS "last score received first" once the caller keeps
    only the score rows). Public like the reads it aggregates; the
    dashboard's route, reused rather than a second enumeration."""
    if _offline():
        if done:
            done(None, NOT_CONNECTED)
        return None

    def landed(r):
        if not done:
            return
        if not r.ok:
            return done(None, NOT_CONNECTED if r.error else why(r))
        d = _json(r)
        if not isinstance(d, dict):
            return done(None, "bad answer")
        done(d.get("kv") or [], None)
    return net.get("%s/api/world/kv/all?limit=%d" % (SERVER, int(limit)),
                   done=landed)


def kv_set(app, key, value, done=None):
    """Write one value: `done(err)`, err None on success. Needs a signed
    -in machine (that is what "log in to save your high score" means),
    and says so without a round trip when there is no token."""
    if not signed_in():
        if done:
            done("not signed in")
        return None
    if _offline():
        if done:
            done(NOT_CONNECTED)
        return None
    import json
    try:
        body = json.dumps({"value": value})
        # MicroPython's dumps does not raise on an object JSON cannot
        # carry — it writes the REPR into the string, making invalid
        # JSON the server would 400 a round trip later. The loads is
        # what actually catches it, here at the call: appdata.save's
        # check-before-write rule, in JSON's terms.
        json.loads(body)
    except (TypeError, ValueError) as e:
        if done:
            done("not JSON-able: %s" % e)
        return None

    def landed(r):
        if not done:
            return
        if r.ok:
            return done(None)
        done(NOT_CONNECTED if r.error else why(r))
    return net.post("%s/api/world/kv?app=%s&k=%s"
                    % (SERVER, _q(app), _q(key)),
                    body=body, headers=_auth({"Content-Type":
                                              "application/json"}),
                    done=landed)


# --------------------------------------------------------------- chat

def chat(since=0, limit=80, done=None):
    return net.get("%s/api/world/chat?since=%d&limit=%d"
                   % (SERVER, since, limit), done=done)


def say(text, done=None):
    import json
    return net.post(SERVER + "/api/world/chat",
                    body=json.dumps({"text": text}),
                    headers=_auth({"Content-Type": "application/json"}),
                    done=done)


# -------------------------------------------------------- files on disk

def safe_name(name, fallback="untitled"):
    """The client-side twin of the server's. This is the end that WRITES,
    so it is the one that matters — see the header."""
    bad = '/\\:*?"<>|'
    out = "".join(ch for ch in (name or "")
                  if ch not in bad and ord(ch) >= 32 and ord(ch) != 127)
    out = out.strip().strip(".").strip()
    return out[:120] or fallback


def _isdir(path):
    try:
        return bool(os.stat(path)[0] & 0x4000)
    except OSError:
        return False


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _walk(top):
    """(relative path, full path) for every FILE under `top`.

    os.walk is not in MicroPython, and ilistdir's type field is the
    portable way to tell a directory from a file — `stat` on every entry
    would be a syscall per name on a filesystem that is flash.
    """
    out = []
    stack = [("", top)]
    while stack:
        rel, full = stack.pop()
        try:
            entries = list(os.ilistdir(full))
        except OSError:
            continue
        for e in entries:
            nm, typ = e[0], e[1]
            r = nm if not rel else rel + "/" + nm
            f = full + "/" + nm
            if typ & 0x4000:
                stack.append((r, f))
            else:
                out.append((r, f))
    out.sort()
    return out


# ------------------------------------------------------------- ustar

def _octal(n, width):
    """`width-1` octal digits then a NUL — ustar's number format."""
    s = "%0*o" % (width - 1, n)
    return s[-(width - 1):].encode() + b"\0"


def _header(name, size):
    h = bytearray(BLOCK)

    def put(off, data, n):
        h[off:off + len(data[:n])] = data[:n]

    nb = name.encode()
    if len(nb) > 100:
        # ustar's prefix field could carry it, but a path that long in a
        # shared archive is a name nobody typed on purpose. Truncating
        # silently would put the file somewhere unexpected, so it is the
        # caller's error and not a guess made here.
        raise ValueError("path too long for tar: " + name)
    put(0, nb, 100)
    put(100, _octal(0o644, 8), 8)          # mode
    put(108, _octal(0, 8), 8)              # uid
    put(116, _octal(0, 8), 8)              # gid
    put(124, _octal(size, 12), 12)
    put(136, _octal(0, 12), 12)            # mtime: 0, so an archive of
    #                                        the same bytes is the same
    #                                        bytes — the sha the board
    #                                        shows then means something.
    put(148, b"        ", 8)               # checksum field, spaces first
    h[156] = ord("0")                      # typeflag: a regular file
    put(257, b"ustar\0", 6)
    put(263, b"00", 2)
    put(148, _octal_chksum(h), 8)
    return bytes(h)


def _octal_chksum(h):
    total = sum(h)
    # Six octal digits, a NUL, then a space — the one field whose layout
    # is not "digits then NUL", and getting it wrong makes an archive
    # that every real tar refuses.
    return ("%06o" % total).encode() + b"\0 "


def tar_dir(path, root=None):
    """A whole directory as one ustar archive, in memory.

    `root` is the member prefix — every entry lands under `root/`, the
    folder's own basename when nothing is passed. `_payload` passes the
    item's shown name instead; see its docstring for why the two must
    not disagree."""
    path = path.rstrip("/")
    base = root or path.split("/")[-1]
    out = bytearray()
    for rel, full in _walk(path):
        data = _read(full)
        out += _header(base + "/" + rel, len(data))
        out += data
        pad = (-len(data)) % BLOCK
        if pad:
            out += bytes(pad)
    out += bytes(BLOCK * 2)                # two empty blocks end it
    return bytes(out)


def _member_ok(name):
    """Is `name` safe to expand under a destination? The zip-slip guard.

    Works on the SEGMENTS rather than on the string: an absolute path,
    any `..`, and any drive-letter colon are refused outright, and the
    depth is tracked so a name that walks up more than it walked down is
    refused even when no single segment looks wrong. String prefix checks
    are what people get wrong here — `dest` of `out` and a member called
    `outside/x` passes a `startswith` and is not under `out` at all.
    """
    if not name or name.startswith("/") or ":" in name:
        return False
    depth = 0
    for part in name.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                return False
            continue
        depth += 1
    return True


def _mkdirs(path):
    # An ABSOLUTE path keeps its leading slash: the old join dropped it,
    # so `_mkdirs("/sd/breaks")` from a REPL standing in /sd/breaks
    # quietly built sd/breaks INSIDE it — junk directories wherever the
    # cwd happened to be, found on the bench.
    made = "/" if path.startswith("/") else ""
    for part in path.split("/"):
        if not part:
            continue
        made = made + part if made in ("", "/") else made + "/" + part
        try:
            os.mkdir(made)
        except OSError:
            pass                            # already there is the goal


def untar(data, dest):
    """Expand an archive under `dest`. -> how many files landed.

    Anything that fails `_member_ok` is SKIPPED rather than raising: one
    hostile name in somebody's upload should cost that entry, not the
    other two hundred, and the count coming back short is the signal.

    **A LEADING SEGMENT THAT IS ALREADY `dest` IS DROPPED**, and without
    that the whole file board hands back apps that cannot start.
    `tar_dir` roots every archive at a name — the folder's own, until
    `_payload` learned to pass the item's — and `save()` then expands it
    under a destination named after the item, so the two prefixes
    stacked up and a download landed at `trippy/trippy/main.py`.

    The comparison is against the destination's LAST SEGMENT, which is
    the item's name — which is why `_payload` roots the archive at the
    shown name too: rooted at the folder's basename, an upload made
    under any other name missed this strip and nested one level deep
    again, the same dead app by the other door.

    Nothing complained. `ui.app_folder` looks for `trippy/main.py`,
    found none, and fell through to `__import__("trippy")` on a
    directory with no `__init__.py` — which in MicroPython imports
    nothing, runs nothing and raises nothing, so `run("trippy")` handed
    back whatever was already on screen. Reported as a downloaded game
    that answers with `<UIScreen object at ...>` and never starts, which
    is precisely the failure ui.app_folder's own docstring describes.

    Stripping rather than expanding at "." keeps the containment: every
    member still lands under `dest`, so a hostile archive cannot write a
    directory of its own choosing beside the user's files.
    """
    _mkdirs(dest)
    root = dest.rstrip("/").split("/")[-1]
    # bytes or a PATH: a body too big to hold arrives as a temp file
    # (net's `into`), and the members stream through an 8 KB buffer —
    # the archive itself is never in memory on that route. Bytes go
    # through BytesIO so both shapes share one loop.
    if isinstance(data, str):
        f = open(data, "rb")
    else:
        import io
        f = io.BytesIO(data)
    n = 0
    try:
        while True:
            head = f.read(BLOCK)
            if len(head) < BLOCK or head[0] == 0:
                break                       # end-of-archive, or truncated
            name = bytes(head[0:100]).split(b"\0")[0].decode()
            try:
                size = int(bytes(head[124:136]).split(b"\0")[0].strip()
                           or b"0", 8)
            except ValueError:
                break                       # not an archive we can read
            typ = chr(head[156]) if head[156] else "0"
            keep = (typ in ("0", "\0")) and _member_ok(name)
            parts = [p for p in name.split("/")
                     if p not in ("", ".", "..")] if keep else []
            if len(parts) > 1 and parts[0] == root:
                parts = parts[1:]           # the archive's own root
            out = full = None
            if keep and parts:
                full = dest + "/" + "/".join(parts)
                if len(parts) > 1:
                    _mkdirs(dest + "/" + "/".join(parts[:-1]))
                out = open(full, "wb")
            wrote = 0
            short = False
            left = size + ((-size) % BLOCK)
            while left > 0:
                b = f.read(min(left, 8192))
                if not b:
                    short = True
                    break
                if out is not None and wrote < size:
                    take = min(len(b), size - wrote)
                    out.write(b[:take] if take < len(b) else b)
                    wrote += take
                left -= len(b)
            if out is not None:
                out.close()
                if short and wrote < size:
                    # a TRUNCATED archive: take back the half-written
                    # file rather than leaving one that lists whole
                    try:
                        os.remove(full)
                    except OSError:
                        pass
                else:
                    n += 1
            if short:
                break
    finally:
        f.close()
    return n
