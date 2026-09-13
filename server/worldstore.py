"""TULIP WORLD's disk: who people are, what they uploaded, what they said.

The friend service's `store.py` is the model — sqlite, one file, no extra
moving part — with one difference that shapes everything here: friend
stores TEXT it generated, and this stores BYTES somebody else chose.

**THE BLOB IS NEVER NAMED BY THE UPLOADER.** A row's payload lives at
`WORLD_DIR/blob/<id>`, an integer this module assigned; the name the
person typed is a column, shown in listings and handed back at download
time. That is the whole answer to path traversal, and it is worth doing
this way round rather than sanitising a name and hoping: `../../etc` and
`C:\\x` and a name that is four thousand characters of NUL are all just
strings in a TEXT column, because nothing ever opens them. `safe_name()`
still exists, for what the CLIENT writes to its own disk — but a bug
there costs one machine, not the server.

WHERE IT LIVES has to survive a deploy, so on Railway that is a VOLUME:
the container filesystem is thrown away every time. `WORLD_DIR` points at
it and the sqlite file sits inside it, so the index and the bytes it
indexes are always on the same disk and can never half-survive. Without
a volume it still works and still forgets, which is right for a laptop
and wrong for production — `/health` says which, so a deploy that
quietly lost its disk is visible rather than mysterious.

ON PASSWORDS. pbkdf2-hmac-sha256, per-user salt, from hashlib — chosen
because it is in the standard library and this repo's deploy installs
its dependency list into a build stage before the source exists (see
requirements.txt), so every added package is a real cost. argon2id or
bcrypt would be better and the day this grows past a hobby BBS it should
change; the iteration count is a named constant so raising it is one
edit, and `PBKDF2_ROUNDS` is stored PER ROW so old rows keep verifying
against the count they were written with.

ON TOKENS. Stored as a sha256 of themselves, never in the clear. A token
is 32 bytes of `secrets` output, so it needs no slow hash — there is
nothing to brute-force — but hashing it means a leaked database hands
over no live sessions. The same argument as passwords, one line cheaper.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from pathlib import Path

import volume

DIR = Path(os.getenv("WORLD_DIR", "/tmp/tulip_world")).expanduser()
DB = DIR / "world.db"
BLOBS = DIR / "blob"
# An item's picture is its app ICON now (world_api's header says why it
# is no longer any PNG somebody picked). The DIRECTORY keeps its old
# name, and so does the `has_image` column: both hold live data on a
# Railway volume, and renaming either would be a migration bought for
# nothing. Everything a reader touches — the functions, the JSON key,
# the routes — says `icon`.
ICONS = DIR / "image"

# The app's own SCREENSHOT, which is a different thing from its icon and
# is why it gets a directory rather than a second use of that one: an
# icon is something the app SHIPS (`<app>/icon.png`, the one file the
# launcher, the task bar and the board all read), and a shot is
# something the BOARD took — the uploading Tulip ran the app for a few
# frames and photographed it. Nothing in the folder, nothing in the tar.
SHOTS = DIR / "shot"

PBKDF2_ROUNDS = int(os.getenv("WORLD_PBKDF2_ROUNDS", "210000"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS person (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,              -- as typed, for display
    lname     TEXT NOT NULL UNIQUE,       -- lowercased: the uniqueness key
    salt      BLOB NOT NULL,
    pw        BLOB NOT NULL,
    rounds    INTEGER NOT NULL,           -- per row, so the cost can rise
    email     TEXT,                       -- optional, for resets. PRIVATE:
                                          -- it never leaves this table
                                          -- except to its own owner
    about     TEXT,                       -- what they want everyone to
                                          -- see. The PUBLIC half, and
                                          -- the reason email is not
    mail_ok   INTEGER NOT NULL DEFAULT 0, -- optional, opt-IN
    ts        INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS token (
    hash      TEXT PRIMARY KEY,           -- sha256 of the token, never the token
    person    INTEGER NOT NULL,
    ts        INTEGER NOT NULL,
    seen      INTEGER NOT NULL,
    FOREIGN KEY (person) REFERENCES person(id)
);

CREATE TABLE IF NOT EXISTS item (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    owner     INTEGER NOT NULL,
    name      TEXT NOT NULL,              -- what they called it. Never a path.
    kind      TEXT NOT NULL,              -- file | folder
    descr     TEXT,
    bytes     INTEGER NOT NULL,
    sha       TEXT NOT NULL,              -- of the stored blob
    has_image INTEGER NOT NULL DEFAULT 0,
    is_app    INTEGER NOT NULL DEFAULT 0, -- the uploader ran it and it ran
    has_shot  INTEGER NOT NULL DEFAULT 0, -- ...and photographed it
    built_on  TEXT,                       -- the sender's tulip VERSION (YYYYMMDD-N)
    by_admin  INTEGER NOT NULL DEFAULT 0, -- posted FOR this owner by the operator
    ts        INTEGER NOT NULL,
    gets      INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (owner) REFERENCES person(id)
);

CREATE TABLE IF NOT EXISTS msg (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    person    INTEGER NOT NULL,
    ts        INTEGER NOT NULL,
    text      TEXT NOT NULL,
    FOREIGN KEY (person) REFERENCES person(id)
);

-- The per-app key/value drawer (a game's high-score table). The APP is
-- the namespace and the value is JSON text this server never parses
-- beyond checking it IS JSON — the same posture as the blobs: bytes in,
-- same bytes out, nothing here ever acts on the content. `who` records
-- the last writer for the day somebody abuses it; it is not an owner,
-- because a high-score table is exactly a row every player writes.
CREATE TABLE IF NOT EXISTS kv (
    app       TEXT NOT NULL,
    k         TEXT NOT NULL,
    v         TEXT NOT NULL,              -- JSON, as the client sent it
    who       INTEGER,                    -- last writer (person id), for audit
    ts        INTEGER NOT NULL,
    PRIMARY KEY (app, k)
);

CREATE INDEX IF NOT EXISTS item_ts ON item(ts DESC);
CREATE INDEX IF NOT EXISTS msg_id  ON msg(id DESC);
"""


def _conn() -> sqlite3.Connection:
    DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB), timeout=10)
    c.row_factory = sqlite3.Row
    return c


_BOOT: dict = {}


# Columns added to `item` after the table already held live rows, in the
# order they arrived. `CREATE TABLE IF NOT EXISTS` cannot add one — it
# sees a table and does nothing at all — so a new column on a store that
# is already on a volume needs this and only this.
_ADDED_COLUMNS = {
    "item": (
        ("is_app", "INTEGER NOT NULL DEFAULT 0"),
        ("has_shot", "INTEGER NOT NULL DEFAULT 0"),
        ("built_on", "TEXT"),
        ("by_admin", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "person": (
        ("about", "TEXT"),
    ),
}


def _migrate(c: sqlite3.Connection) -> None:
    """Add any column this build knows about and the disk does not.

    **THE SCHEMA IS RUN ON EVERY START AND CANNOT DO THIS.** Every
    statement in it is `CREATE ... IF NOT EXISTS`, which is exactly right
    for a table and silently useless for a column: the table exists, so
    the whole statement is skipped and the new column never appears. A
    deploy would then come up, list the board, and 500 on the first row
    it read — which is the worst shape a migration bug has, because
    every test against a FRESH store passes (there the CREATE runs in
    full and the columns are there by definition).

    Read the columns, add the missing ones, and be a no-op ever after.
    ALTER TABLE ADD COLUMN with a constant default is the one alteration
    sqlite does cheaply and without rewriting the table.
    """
    for table, cols in _ADDED_COLUMNS.items():
        have = {r[1] for r in c.execute("PRAGMA table_info(%s)" % table)}
        if not have:
            continue               # a brand new store: SCHEMA just made it
        for name, decl in cols:
            if name not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s"
                          % (table, name, decl))


def setup() -> None:
    BLOBS.mkdir(parents=True, exist_ok=True)
    ICONS.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    # COUNT THIS START, on the disk itself. See volume.py: `durable()`
    # below can only tell you the path is spelled like a volume, and a
    # volume that failed to mount leaves an ordinary directory at that
    # same path — so the check passes while every deploy eats the board.
    _BOOT.update(volume.note_boot(DIR))
    c = _conn()
    try:
        c.executescript(SCHEMA)
        _migrate(c)
        c.commit()
    finally:
        c.close()


def durable() -> bool:
    """Is this MEANT to survive a redeploy?

    The path, and only the path — which is the CONFIGURATION and not the
    fact. `boots` below is the fact. Kept as it was because a laptop
    running out of /tmp is genuinely not durable and should say so, and
    because it is the one question that can be answered before anything
    has ever started here.
    """
    return not str(DIR).startswith("/tmp")


def boots() -> int:
    """How many times a store here has started — 1 for ever means the
    disk is not surviving restarts. See volume.py."""
    return (_BOOT or volume.read(DIR)).get("boots", 0)


def stats() -> dict:
    c = _conn()
    try:
        q = lambda s: c.execute(s).fetchone()[0]        # noqa: E731
        return {
            "people": q("SELECT COUNT(*) FROM person"),
            "items": q("SELECT COUNT(*) FROM item"),
            "messages": q("SELECT COUNT(*) FROM msg"),
            "bytes": q("SELECT COALESCE(SUM(bytes),0) FROM item"),
            "durable": durable(),
            # THE EMPIRICAL HALF. `durable` says the path is
            # meant to persist; this says whether anything
            # ever has. Stuck at 1 across real redeploys is
            # the alarm -- see volume.py.
            "boots": boots(),
        }
    finally:
        c.close()


# ---------------------------------------------------------------- names

# What a NAME may contain — applied to the copy a client is told to write
# to its own disk, never to anything this server opens. Everything that
# could mean "somewhere else" is gone: both separators, the drive-letter
# colon, and every C0 control character (a newline in a filename is a
# display attack on whoever lists the directory).
_BAD = set('/\\:*?"<>|') | {chr(i) for i in range(32)} | {chr(127)}


def safe_name(name: str, fallback: str = "untitled") -> str:
    """A name a client can write to its own root without being tricked.

    Note the ORDER: strip the separators FIRST, then the dots. Doing it
    the other way lets `..%2f..` survive as `....` and then collapse back
    into something meaningful on a client that normalises differently
    from us. And a name that is nothing but dots and separators is not a
    name at all, so it becomes the fallback rather than the empty string
    (which some filesystems accept and nobody can then delete).
    """
    out = "".join(ch for ch in (name or "") if ch not in _BAD)
    out = out.strip().strip(".").strip()
    return out[:120] or fallback


# ------------------------------------------------------------- people

def _hash_pw(password: str, salt: bytes, rounds: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)


def _tok_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def name_taken(name: str) -> bool:
    c = _conn()
    try:
        return c.execute("SELECT 1 FROM person WHERE lname=?",
                         (name.strip().lower(),)).fetchone() is not None
    finally:
        c.close()


def register(name: str, password: str, email: str = "",
             mail_ok: bool = False, about: str = "") -> tuple[int, str]:
    """-> (person id, a fresh token). Raises ValueError if the name is taken.

    The UNIQUE index on `lname` is what actually enforces uniqueness, not
    the check above it: two registrations of the same name in the same
    instant both pass a SELECT and only one can pass the INSERT. The
    caller's pre-check exists to give a friendly answer in the common
    case; this is what makes it true.
    """
    name = name.strip()
    salt = secrets.token_bytes(16)
    c = _conn()
    try:
        try:
            cur = c.execute(
                "INSERT INTO person (name, lname, salt, pw, rounds, email,"
                " mail_ok, about, ts) VALUES (?,?,?,?,?,?,?,?,?)",
                (name, name.lower(), salt,
                 _hash_pw(password, salt, PBKDF2_ROUNDS), PBKDF2_ROUNDS,
                 email.strip() or None, 1 if mail_ok else 0,
                 (about or "").strip() or None,
                 int(time.time() * 1000)))
        except sqlite3.IntegrityError:
            raise ValueError("that name is taken")
        pid = cur.lastrowid
        c.commit()
    finally:
        c.close()
    return pid, issue_token(pid)


def check_password(name: str, password: str) -> int | None:
    """-> person id, or None. Constant-time on the hash compare."""
    c = _conn()
    try:
        r = c.execute("SELECT id, salt, pw, rounds FROM person WHERE lname=?",
                      (name.strip().lower(),)).fetchone()
    finally:
        c.close()
    if not r:
        # Spend the same work anyway, so "no such user" and "wrong
        # password" cannot be told apart by how long the answer took.
        _hash_pw(password, b"0" * 16, PBKDF2_ROUNDS)
        return None
    if hmac.compare_digest(_hash_pw(password, r["salt"], r["rounds"]),
                           r["pw"]):
        return int(r["id"])
    return None


def issue_token(person: int) -> str:
    tok = secrets.token_urlsafe(32)
    now = int(time.time() * 1000)
    c = _conn()
    try:
        c.execute("INSERT INTO token (hash, person, ts, seen) VALUES (?,?,?,?)",
                  (_tok_hash(tok), person, now, now))
        c.commit()
    finally:
        c.close()
    return tok


def whoami(token: str) -> dict | None:
    """-> the person a token belongs to, or None. Also stamps `seen`."""
    if not token:
        return None
    c = _conn()
    try:
        r = c.execute(
            "SELECT p.id, p.name, p.email, p.mail_ok, p.about, p.ts"
            " FROM token t"
            " JOIN person p ON p.id = t.person WHERE t.hash=?",
            (_tok_hash(token),)).fetchone()
        if not r:
            return None
        c.execute("UPDATE token SET seen=? WHERE hash=?",
                  (int(time.time() * 1000), _tok_hash(token)))
        c.commit()
        return {"id": int(r["id"]), "name": r["name"], "email": r["email"],
                "mail_ok": bool(r["mail_ok"]), "about": r["about"] or "",
                "since": int(r["ts"])}
    finally:
        c.close()


def set_about(person_id: int, about: str) -> None:
    c = _conn()
    try:
        c.execute("UPDATE person SET about=? WHERE id=?",
                  ((about or "").strip() or None, person_id))
        c.commit()
    finally:
        c.close()


def person(name: str) -> dict | None:
    """THE PUBLIC VIEW OF SOMEBODY, and the whole point of it is what is
    NOT here.

    No e-mail, ever — not to another signed-in user, not to an admin
    route, not by accident through a `SELECT *`. That is why this
    function exists at all rather than callers reaching for the row:
    the columns are NAMED, so a field added to `person` tomorrow is
    private until somebody deliberately adds it here. An address that
    wants sharing goes in `about`, which its owner wrote and can
    delete.
    """
    c = _conn()
    try:
        r = c.execute(
            "SELECT p.name, p.about, p.ts,"
            " (SELECT COUNT(*) FROM item i WHERE i.owner = p.id) AS items"
            " FROM person p WHERE p.lname=?",
            (name.strip().lower(),)).fetchone()
        if not r:
            return None
        return {"name": r["name"], "about": r["about"] or "",
                "since": int(r["ts"]), "items": int(r["items"])}
    finally:
        c.close()


def forget_token(token: str) -> None:
    c = _conn()
    try:
        c.execute("DELETE FROM token WHERE hash=?", (_tok_hash(token),))
        c.commit()
    finally:
        c.close()


# -------------------------------------------------------------- items

def blob_path(item_id: int) -> Path:
    return BLOBS / str(int(item_id))


def icon_path(item_id: int) -> Path:
    return ICONS / str(int(item_id))


def shot_path(item_id: int) -> Path:
    return SHOTS / str(int(item_id))


def add_item(owner: int, name: str, kind: str, descr: str,
             data: bytes, is_app: bool = False,
             built_on: str = "", by_admin: bool = False) -> int:
    """Write the bytes, then the row — in that order, deliberately.

    A row whose blob is missing is a listing entry that 404s on download;
    a blob with no row is a file nobody can see, which the next sweep can
    collect. The second is the better failure, so the bytes land first.

    **AND IT REPLACES THE SAME PERSON'S ITEM OF THAT NAME.** A board is a
    list of things people made, not of every time they pressed send:
    uploading `trippy` twice put two of them on it, the old above or
    below the new with nothing to tell them apart but a timestamp nobody
    reads. Owner-scoped, so two people may each have a `trippy`.

    NEW FIRST, OLD SECOND, and that order is the whole safety of it. A
    crash between the two leaves BOTH — which the listing hides, since it
    shows the newest of each pair — where deleting first would leave
    somebody with neither. The client asks before it gets here (see
    `mine_named`); this is what makes the replace true rather than a
    promise the listing merely appears to keep.
    """
    old = mine_named(owner, name)
    row_id = _reserve(owner, name, kind, descr, len(data),
                      hashlib.sha256(data).hexdigest(), is_app, built_on,
                      by_admin)
    blob_path(row_id).write_bytes(data)
    if old and old["id"] != row_id:
        if old["gets"]:
            _carry_gets(row_id, old["gets"])
        delete_item(old["id"], owner)
    return row_id


def _carry_gets(item_id: int, gets: int) -> None:
    """The download count rides across a replace. The count is about the
    THING — this person's `trippy` — and a new version is the same thing,
    better; a counter that zeroed on every update would punish exactly
    the uploads a board wants."""
    c = _conn()
    try:
        c.execute("UPDATE item SET gets=? WHERE id=?", (gets, item_id))
        c.commit()
    finally:
        c.close()


def _reserve(owner: int, name: str, kind: str, descr: str,
             size: int, sha: str, is_app: bool = False,
             built_on: str = "", by_admin: bool = False) -> int:
    c = _conn()
    try:
        cur = c.execute(
            "INSERT INTO item"
            " (owner, name, kind, descr, bytes, sha, is_app, built_on,"
            "  by_admin, ts)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (owner, name, kind, descr or "", size, sha, 1 if is_app else 0,
             built_on or "", 1 if by_admin else 0,
             int(time.time() * 1000)))
        c.commit()
        return int(cur.lastrowid)
    finally:
        c.close()


def set_icon(item_id: int, data: bytes) -> None:
    icon_path(item_id).write_bytes(data)
    c = _conn()
    try:
        c.execute("UPDATE item SET has_image=1 WHERE id=?", (item_id,))
        c.commit()
    finally:
        c.close()


def set_app(item_id: int, is_app: bool) -> None:
    """Tag an item that already exists. The upload path sets this at
    INSERT (`_reserve`) and that is the only way a new item gets it;
    this is for the BACKFILL — every row uploaded before the column
    existed, which cannot be re-sent without somebody's token and
    should not have to be."""
    c = _conn()
    try:
        c.execute("UPDATE item SET is_app=? WHERE id=?",
                  (1 if is_app else 0, item_id))
        c.commit()
    finally:
        c.close()


def set_shot(item_id: int, data: bytes) -> None:
    """The screenshot the uploading Tulip took. Same shape as set_icon
    and deliberately a separate blob and a separate flag: an item can
    have either, both or neither, and an app that will not run is
    exactly the case with a tag and no picture."""
    shot_path(item_id).write_bytes(data)
    c = _conn()
    try:
        c.execute("UPDATE item SET has_shot=1 WHERE id=?", (item_id,))
        c.commit()
    finally:
        c.close()


def _item_dict(r: sqlite3.Row) -> dict:
    # `app` is the UPLOADER'S CLAIM and the server cannot check it — it
    # never unpacks the archive (see world_api's header), so whether
    # there is a main.py in there declaring a UIScreen is not a question
    # it can ask. That is fine, because this is a TAG and not a
    # permission: the worst a liar achieves is a wrong pill on their own
    # row. What a client MAY rely on is that it says what the machine
    # that sent it found, which is `appshot.looks_like_app` plus a run.
    return {"id": int(r["id"]), "name": r["name"], "kind": r["kind"],
            "descr": r["descr"] or "", "bytes": int(r["bytes"]),
            "sha": r["sha"], "icon": bool(r["has_image"]),
            "app": bool(r["is_app"]), "shot": bool(r["has_shot"]),
            # the tulip VERSION the sender was running (YYYYMMDD-N), ""
            # where the sender never said -- every row from before the
            # column, and every client from before the field. A reader
            # compares it against its own build_info.VERSION to say
            # "made on a newer Tulip"; "" must stay silent, since a
            # board full of warnings about old uploads is noise.
            "built_on": r["built_on"] or "",
            "ts": int(r["ts"]), "gets": int(r["gets"]),
            # "" where the owner's account is gone — see _ITEM_SQL.
            "owner": r["owner_name"] or ""}


# LEFT JOIN, and that is a decision about DELETING AN ACCOUNT. The admin
# panel removes a person and leaves their files and messages standing
# (see `delete_person`) — with an inner join those rows would not be
# deleted, they would become INVISIBLE: gone from the board, gone from
# the admin, still on the disk, still counted by `stats()`, and
# unreachable by the one screen that could clear them. So an orphaned row
# still lists, with no owner name on it, and the operator can see it and
# decide. Readers show `owner == ""` however they like; the admin says
# "(deleted)".
_ITEM_SQL = ("SELECT i.*, p.name AS owner_name FROM item i"
             " LEFT JOIN person p ON p.id = i.owner")


# THE NEWEST OF EACH (name, owner), AND NOTHING ELSE. A board is a list
# of THINGS people made, not of every time they pressed send: uploading
# `trippy` twice put two `trippy`s on it, the old one above or below the
# new one with nothing to tell them apart but a timestamp nobody reads.
#
# `add_item` already deletes the row it supersedes, so nothing new can
# duplicate — this is what hides the pairs that were made BEFORE it did,
# which are real rows on a real volume and not ours to delete on a
# listing query.
#
# MAX(i.id), not MAX(i.ts): two uploads inside one second share a
# timestamp (ts is whole seconds) and the tie would be broken by
# whatever order sqlite felt like, so the same query could answer
# differently twice. The id is monotonic by construction.
_NEWEST = (" i.id IN (SELECT MAX(id) FROM item GROUP BY owner, name)")


def parse_query(q: str) -> tuple[str, str]:
    """-> (words, owner). `from:pokey` filters by WHO uploaded it.

    A FILTER IN THE QUERY BOX, atlas's rule for the same reason: the
    board's search is one text field, and "everything by this person" is
    the second thing anybody wants from it — tapping their name on a
    card is how you ask, and the box is then showing WHAT it asked so
    the search is one you can read, edit and re-run rather than a mode
    the app is silently in.

    `from:` is stripped wherever it appears and whatever its case, and
    the words either side of it stay words: `from:pokey drums` is that
    person's drums. Only the LAST one counts if somebody types two —
    two owners is always the empty set, so the alternative is a query
    that cannot match anything, and quietly meaning the last is what
    every search box does.
    """
    words, owner = [], ""
    for tok in (q or "").split():
        if len(tok) > 5 and tok[:5].lower() == "from:":
            owner = tok[5:]
        else:
            words.append(tok)
    return " ".join(words), owner


def items(limit: int = 60, offset: int = 0, q: str = "") -> dict:
    c = _conn()
    try:
        args: list = []
        where = " WHERE" + _NEWEST
        q, owner = parse_query(q)
        if owner:
            # Matched the way sign-in matches a name and the way
            # `/person/{name}` looks one up — case-insensitively — so a
            # name tapped off a card finds that person whatever case it
            # was typed in. `p` is already joined by _ITEM_SQL, but the
            # COUNT below is over `item` alone, so this goes through the
            # person table by subquery rather than by the join.
            where += (" AND i.owner IN (SELECT id FROM person"
                      " WHERE lname=?)")
            args.append(owner.strip().lower())
        if q:
            where += " AND (i.name LIKE ? OR i.descr LIKE ?)"
            args += ["%" + q + "%", "%" + q + "%"]
        total = c.execute("SELECT COUNT(*) FROM item i" + where,
                          args).fetchone()[0]
        rows = c.execute(
            _ITEM_SQL + where + " ORDER BY i.ts DESC LIMIT ? OFFSET ?",
            list(args) + [max(1, min(limit, 200)), max(0, offset)]).fetchall()
        return {"total": int(total),
                "items": [_item_dict(r) for r in rows]}
    finally:
        c.close()


def mine_named(owner: int, name: str) -> dict | None:
    """This person's existing item of that name, or None.

    What the client asks BEFORE uploading, so it can say "this will
    replace your existing X" rather than silently making a second one.
    Owner-scoped: two people may both have a `trippy` and neither
    replaces the other."""
    c = _conn()
    try:
        r = c.execute(_ITEM_SQL + " WHERE i.owner=? AND i.name=?"
                      " ORDER BY i.id DESC LIMIT 1",
                      (owner, name)).fetchone()
        return _item_dict(r) if r else None
    finally:
        c.close()


def item(item_id: int) -> dict | None:
    c = _conn()
    try:
        r = c.execute(_ITEM_SQL + " WHERE i.id=?", (item_id,)).fetchone()
        return _item_dict(r) if r else None
    finally:
        c.close()


def person_id(name: str) -> int | None:
    """A person's numeric id from their NAME, for the admin upload.

    Case-insensitive, matching how sign-in matches a name — the operator
    types what they see on the board, and the board shows whatever case
    the account was registered in. Returns None for somebody who does
    not exist, which the caller must turn into a refusal: posting on
    behalf of a person who has never registered would INVENT an
    attribution, and nothing on this board should be able to do that."""
    if not name:
        return None
    c = _conn()
    try:
        r = c.execute("SELECT id FROM person WHERE lower(name)=lower(?)",
                      (name.strip(),)).fetchone()
        return int(r["id"]) if r else None
    finally:
        c.close()


def item_owner(item_id: int) -> int | None:
    """The owner's numeric id, for the admin replace — `item()` answers
    with the owner's NAME, which is the right shape everywhere else."""
    c = _conn()
    try:
        r = c.execute("SELECT owner FROM item WHERE id=?",
                      (item_id,)).fetchone()
        return int(r["owner"]) if r else None
    finally:
        c.close()


def count_get(item_id: int) -> None:
    c = _conn()
    try:
        c.execute("UPDATE item SET gets = gets + 1 WHERE id=?", (item_id,))
        c.commit()
    finally:
        c.close()


def delete_item(item_id: int, owner: int) -> bool:
    """Owner-only. Returns False if it isn't theirs (or isn't there)."""
    c = _conn()
    try:
        cur = c.execute("DELETE FROM item WHERE id=? AND owner=?",
                        (item_id, owner))
        c.commit()
        gone = cur.rowcount > 0
    finally:
        c.close()
    if gone:
        for p in (blob_path(item_id), icon_path(item_id),
                  shot_path(item_id)):
            try:
                p.unlink()
            except OSError:
                pass                      # already gone is the wanted state
    return gone


# ----------------------------------------------------------------- kv

def kv_set(app: str, key: str, value_json: str, who: int | None) -> None:
    """Write one key. INSERT OR REPLACE, because the last write winning
    is the whole contract — a high-score table is rewritten wholesale by
    whoever just finished a game."""
    c = _conn()
    try:
        c.execute("INSERT OR REPLACE INTO kv (app, k, v, who, ts)"
                  " VALUES (?,?,?,?,?)",
                  (app, key, value_json, who, int(time.time() * 1000)))
        c.commit()
    finally:
        c.close()


def kv_get(app: str, key: str) -> str | None:
    """The JSON text last written, or None. A missing key is a normal
    state (the first boot of every game that keeps scores), not an
    error, so it is None rather than a raise."""
    c = _conn()
    try:
        r = c.execute("SELECT v FROM kv WHERE app=? AND k=?",
                      (app, key)).fetchone()
        return r["v"] if r else None
    finally:
        c.close()


def kv_all(limit: int = 500) -> list[dict]:
    """Every key on the shelf, newest write first — the dashboard's view.
    The value comes back as stored (JSON text); the caller decodes. The
    writer's NAME rides along because "who last wrote this" is the whole
    reason `who` is a column."""
    c = _conn()
    try:
        rows = c.execute(
            "SELECT k.app, k.k, k.v, k.ts, p.name AS who FROM kv k"
            " LEFT JOIN person p ON p.id = k.who"
            " ORDER BY k.ts DESC LIMIT ?",
            (max(1, min(limit, 2000)),)).fetchall()
        return [{"app": r["app"], "k": r["k"], "v": r["v"],
                 "ts": int(r["ts"]), "who": r["who"] or ""} for r in rows]
    finally:
        c.close()


def kv_count(app: str) -> int:
    """How many keys an app already holds — what the ceiling is checked
    against before a NEW key lands."""
    c = _conn()
    try:
        return int(c.execute("SELECT COUNT(*) FROM kv WHERE app=?",
                             (app,)).fetchone()[0])
    finally:
        c.close()


# --------------------------------------------------------------- chat

def say(person: int, text: str) -> int:
    c = _conn()
    try:
        cur = c.execute(
            "INSERT INTO msg (person, ts, text) VALUES (?,?,?)",
            (person, int(time.time() * 1000), text))
        c.commit()
        return int(cur.lastrowid)
    finally:
        c.close()


def messages(since: int = 0, limit: int = 80) -> dict:
    """Newest `limit` after `since`, returned OLDEST FIRST.

    The query has to be DESC to get the newest ones when the room is
    busier than one screenful, and a chat window has to render oldest at
    the top — so it is reversed here rather than in every client that
    ever talks to this.
    """
    c = _conn()
    try:
        rows = c.execute(
            "SELECT m.id, m.ts, m.text, p.name FROM msg m"
            " LEFT JOIN person p ON p.id = m.person"
            " WHERE m.id > ? ORDER BY m.id DESC LIMIT ?",
            (since, max(1, min(limit, 200)))).fetchall()
        out = [{"id": int(r["id"]), "ts": int(r["ts"]),
                "who": r["name"] or "", "text": r["text"]}
               for r in reversed(rows)]
        last = c.execute("SELECT COALESCE(MAX(id),0) FROM msg").fetchone()[0]
        return {"messages": out, "last": int(last)}
    finally:
        c.close()


# ------------------------------------------------------- the admin's half
#
# Everything below is reachable ONLY from the operator's panel (see
# world_api's `/admin`), and it is separated from the rest of this module
# on purpose: every function above answers a question some stranger on
# the internet is allowed to ask, and every function below edits or
# deletes somebody else's work. Two different review standards, so two
# different sections.
#
# THE E-MAIL RULE STILL HOLDS, with exactly one hole cut in it. `person()`
# names its columns so a field added tomorrow is private by default, and
# that is still the PUBLIC view. `people()` here does return the address,
# because the operator is the one person who has to be able to answer
# "who is this account" and "who asked to be mailed" — and it is only
# ever served behind the admin gate. Nothing else in this file grew an
# e-mail.


def people(limit: int = 500) -> list[dict]:
    """Every account, newest first, with what they hold.

    The counts are subqueries rather than joins because a person with no
    items and no messages must still appear — they are the commonest
    account on a board and the likeliest thing an operator is looking
    for.
    """
    c = _conn()
    try:
        rows = c.execute(
            "SELECT p.id, p.name, p.email, p.about, p.mail_ok, p.ts,"
            " (SELECT COUNT(*) FROM item  i WHERE i.owner  = p.id) AS items,"
            " (SELECT COUNT(*) FROM msg   m WHERE m.person = p.id) AS msgs,"
            " (SELECT COUNT(*) FROM token t WHERE t.person = p.id) AS toks"
            " FROM person p ORDER BY p.ts DESC LIMIT ?",
            (max(1, min(int(limit), 2000)),)).fetchall()
        return [{"id": int(r["id"]), "name": r["name"],
                 "email": r["email"] or "", "about": r["about"] or "",
                 "mail_ok": bool(r["mail_ok"]), "since": int(r["ts"]),
                 "items": int(r["items"]), "msgs": int(r["msgs"]),
                 "tokens": int(r["toks"])} for r in rows]
    finally:
        c.close()


def set_person(person_id: int, **fields) -> bool:
    """Edit an account. Only the four columns the panel offers.

    AN ALLOWLIST RATHER THAN **fields STRAIGHT INTO SQL, because the
    other four columns are `salt`, `pw`, `rounds` and `lname` — the
    password and the uniqueness key. A typo in the panel must not be able
    to reach any of them, and a column added later must not become
    editable by having been added.
    """
    sets, args = [], []
    if "name" in fields:
        name = (fields["name"] or "").strip()
        if not name:
            raise ValueError("A name cannot be empty.")
        # `lname` moves WITH the name or the two disagree, and it is the
        # UNIQUE key sign-in matches on — a rename that left it behind
        # would be an account nobody could log in to.
        sets += ["name=?", "lname=?"]
        args += [name, name.lower()]
    if "email" in fields:
        sets.append("email=?")
        args.append((fields["email"] or "").strip() or None)
    if "about" in fields:
        sets.append("about=?")
        args.append((fields["about"] or "").strip() or None)
    if "mail_ok" in fields:
        sets.append("mail_ok=?")
        args.append(1 if fields["mail_ok"] else 0)
    if not sets:
        return False
    c = _conn()
    try:
        try:
            cur = c.execute("UPDATE person SET %s WHERE id=?" % ",".join(sets),
                            args + [int(person_id)])
        except sqlite3.IntegrityError:
            # The UNIQUE index on lname is what actually decides a
            # rename, the same way it decides a registration.
            raise ValueError("That name is taken.")
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def delete_person(person_id: int) -> dict:
    """Delete the ACCOUNT and its sign-ins. Nothing else.

    Their files, their messages and their kv writes STAY — this is the
    operator's own choice, and it is the reason the listing queries are
    LEFT JOINs (see _ITEM_SQL): an orphaned row goes on showing, with no
    owner on it, so it can be seen and dealt with one at a time rather
    than quietly disappearing off the board while still eating the disk.
    The counts come back so the panel can say what was left behind.
    """
    person_id = int(person_id)
    c = _conn()
    try:
        r = c.execute("SELECT name FROM person WHERE id=?",
                      (person_id,)).fetchone()
        if not r:
            return {}
        items = c.execute("SELECT COUNT(*) FROM item WHERE owner=?",
                          (person_id,)).fetchone()[0]
        msgs = c.execute("SELECT COUNT(*) FROM msg WHERE person=?",
                         (person_id,)).fetchone()[0]
        # The tokens go with the account, always: a live session is the
        # one thing "deleted" cannot be allowed to mean "still signed in".
        c.execute("DELETE FROM token WHERE person=?", (person_id,))
        c.execute("DELETE FROM person WHERE id=?", (person_id,))
        c.commit()
        return {"name": r["name"], "items": int(items), "msgs": int(msgs)}
    finally:
        c.close()


def admin_delete_item(item_id: int) -> bool:
    """`delete_item` without the owner check — and with the blobs.

    It goes through delete_item with the row's real owner rather than
    spelling the DELETE again, so there is ONE place that knows a
    deleted item also takes its blob, its icon and its shot off the
    disk. An orphaned row (owner deleted) has no person to look up, so
    the raw id is used and the same cleanup runs.
    """
    item_id = int(item_id)
    c = _conn()
    try:
        r = c.execute("SELECT owner FROM item WHERE id=?",
                      (item_id,)).fetchone()
    finally:
        c.close()
    if not r:
        return False
    return delete_item(item_id, int(r["owner"]))


def set_item(item_id: int, **fields) -> bool:
    """Edit an item's TEXT and its flags. Never its bytes.

    `bytes`, `sha`, `has_image` and `has_shot` describe files on the
    disk, so they are not editable here — a row claiming a shot that is
    not there draws a broken image on the board. Replacing the payload
    is `admin_replace`, which writes the blob and the row together.
    """
    sets, args = [], []
    if "name" in fields:
        name = safe_name(fields["name"] or "")
        sets.append("name=?")
        args.append(name)
    if "descr" in fields:
        sets.append("descr=?")
        args.append((fields["descr"] or "").strip() or None)
    if "is_app" in fields:
        sets.append("is_app=?")
        args.append(1 if fields["is_app"] else 0)
    if not sets:
        return False
    c = _conn()
    try:
        cur = c.execute("UPDATE item SET %s WHERE id=?" % ",".join(sets),
                        args + [int(item_id)])
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def set_msg(msg_id: int, text: str) -> bool:
    c = _conn()
    try:
        cur = c.execute("UPDATE msg SET text=? WHERE id=?",
                        (text, int(msg_id)))
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def delete_msg(msg_id: int) -> bool:
    c = _conn()
    try:
        cur = c.execute("DELETE FROM msg WHERE id=?", (int(msg_id),))
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()


def kv_delete(app: str, key: str) -> bool:
    c = _conn()
    try:
        cur = c.execute("DELETE FROM kv WHERE app=? AND k=?", (app, key))
        c.commit()
        return cur.rowcount > 0
    finally:
        c.close()
