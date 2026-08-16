"""Every app Friend has written, kept.

SQLite, one file, no server — the same choice tulipcc's world API makes,
and for the same reasons: it is in the standard library, it survives a
restart, and it can answer a search without another moving part.

**IT IS BUILT FOR THE APP STORE, not just for the dashboard.** The
dashboard is a page somebody looks at; the store is an app on a Tulip
asking "what has anybody made that plays drums". Those want the same
rows and different queries, so the schema is shaped for the harder one:

  * every generation is a ROW, including the failures — what people ask
    for and do not get is the more interesting half of that question;
  * an update POINTS AT its parent, so a folder's history is a chain and
    the app store can show the newest of a lineage rather than eight
    near-identical drafts;
  * the files come back as one JSON blob, because what a machine wants
    to download is exactly what was sent;
  * `fts` is a full-text index over the request and the code, which is
    the query the store is going to want and is free to keep in step.

WHERE IT LIVES has to survive a deploy, and on Railway that means a
VOLUME: the container filesystem is thrown away every time. `FRIEND_DB`
points at it. Without one it still works and still forgets, which is
correct for a laptop and wrong for production — `/health` reports which,
so a deploy that quietly lost its disk is visible rather than
mysterious.

ON IP ADDRESSES. They are stored, because rate limiting and abuse
handling need them and because the operator asked. They are personal
data: an IP plus a timestamp identifies a household. So they are never
returned by the public search — only by the admin views — and
`FRIEND_IP_DAYS` sets how long they are kept before they are blanked,
which `prune()` does on a schedule the API calls. Keeping them for ever
by default would be a decision nobody made on purpose.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import volume

DB = Path(os.getenv("FRIEND_DB", "/tmp/tulip_friend.db")).expanduser()
IP_DAYS = int(os.getenv("FRIEND_IP_DAYS", "30"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS gen (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       INTEGER NOT NULL,           -- ms since epoch
    ip       TEXT,                       -- blanked after FRIEND_IP_DAYS
    who      TEXT,                       -- the TULIP WORLD account that
                                         -- asked, resolved from their
                                         -- token by the world service.
                                         -- ADMIN-ONLY on the way out,
                                         -- like `ip`: a name on the
                                         -- board is public, but "who
                                         -- asked for what" is not
    app      TEXT NOT NULL,              -- the folder name asked for
    request  TEXT NOT NULL,              -- what the person typed
    parent   INTEGER,                    -- the row this one CHANGED
    kind     TEXT NOT NULL,              -- new | change | repair
    ok       INTEGER NOT NULL,
    why      TEXT,                       -- when not ok, in words
    code     TEXT,                       -- main.py, for search and reading
    files    TEXT,                       -- {name: text} as JSON, what was sent
    assets   TEXT,                       -- [{name, path, size}] as JSON
    note     TEXT,
    model    TEXT,
    secs     REAL,
    tokens   TEXT,                      -- {in, out, cache} as JSON
    sent     TEXT,                      -- THE INPUT: the user turn as the
                                        -- model actually received it —
                                        -- the framed request, the files
                                        -- that rode with it and the
                                        -- folder's art listing. `files`
                                        -- below is the OUTPUT, which is
                                        -- a different thing with a
                                        -- confusingly similar name
    edits    TEXT,                      -- the SEARCH/REPLACE blocks, when
                                        -- the answer was a CHANGE and not
                                        -- a rewrite. What the model sent,
                                        -- verbatim -- `code` is the result
    answer   TEXT,                      -- THE MODEL'S LAST TURN, verbatim,
                                        -- fences and prose and all. `code`
                                        -- is what was DERIVED from it, and
                                        -- keeping only that is how a
                                        -- generation that came back short
                                        -- became unanswerable after the
                                        -- fact: the file was 628 lines of
                                        -- an 873-line app and nothing
                                        -- anywhere said whether the answer
                                        -- was cut off or the model simply
                                        -- stopped. Those are different
                                        -- faults with different fixes
    stop     TEXT                       -- ...and `stop_reason` is which.
                                        -- end_turn = the model thought it
                                        -- had finished; max_tokens = it
                                        -- ran out of room
);
CREATE INDEX IF NOT EXISTS gen_ts ON gen(ts);
CREATE INDEX IF NOT EXISTS gen_app ON gen(app);
CREATE INDEX IF NOT EXISTS gen_parent ON gen(parent);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
    request, code, app, content='gen', content_rowid='id');
"""

# fts5 is compiled into most SQLite builds and not all of them; a search
# that degrades to LIKE is much better than a server that will not start.
_fts = True


def _conn() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB), timeout=10)
    c.row_factory = sqlite3.Row
    return c


_BOOT: dict = {}


def setup() -> None:
    global _fts
    # COUNT THIS START on the disk itself, beside the database. See
    # volume.py: durable() can only tell you the path is spelled like a
    # volume, and a volume that failed to mount leaves an ordinary
    # directory at that same path.
    _BOOT.update(volume.note_boot(DB.parent))
    c = _conn()
    try:
        for stmt in SCHEMA.strip().split(";\n"):
            if not stmt.strip():
                continue
            try:
                c.execute(stmt)
            except sqlite3.OperationalError as exc:
                if "fts5" in str(exc).lower():
                    _fts = False
                else:
                    raise
        # COLUMNS ADDED AFTER THE FIRST DEPLOY. `CREATE TABLE IF NOT
        # EXISTS` does nothing at all to a table that already exists, so
        # a new column reaches a live database only through an ALTER —
        # and this one runs against a Railway volume with real rows in
        # it. "duplicate column" is the expected answer on every boot
        # after the one that adds it, so it is not an error; anything
        # else is.
        for col, decl in (("edits", "TEXT"), ("sent", "TEXT"),
                          ("answer", "TEXT"), ("stop", "TEXT"),
                          ("who", "TEXT")):
            try:
                c.execute("ALTER TABLE gen ADD COLUMN %s %s" % (col, decl))
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise
        c.commit()
    finally:
        c.close()


def durable() -> bool:
    """Is the database somewhere a deploy is MEANT not to throw away?

    A path under /tmp is a laptop, or a Railway container with no volume
    mounted — which looks identical to working until the first redeploy
    takes the lot.

    It answers about the PATH, which is the configuration and not the
    fact: a volume that fails to mount leaves an ordinary directory at
    the same path and this still says yes. `boots()` is the empirical
    half — see volume.py.
    """
    return not str(DB).startswith("/tmp")


def boots() -> int:
    """How many times a store here has started. 1 for ever means the
    disk is not surviving restarts, which `durable()` cannot see."""
    return (_BOOT or volume.read(DB.parent)).get("boots", 0)


def add(**kw) -> int:
    cols = ("ts", "ip", "who", "app", "request", "parent", "kind", "ok",
            "why", "code", "files", "assets", "note", "model", "secs",
            "tokens", "edits", "sent", "answer", "stop")
    row = {k: kw.get(k) for k in cols}
    row["ts"] = row["ts"] or int(time.time() * 1000)
    row["ok"] = 1 if row["ok"] else 0
    for j in ("files", "assets", "tokens"):
        if row[j] is not None and not isinstance(row[j], str):
            row[j] = json.dumps(row[j])
    c = _conn()
    try:
        cur = c.execute(
            "INSERT INTO gen (%s) VALUES (%s)"
            % (",".join(cols), ",".join("?" * len(cols))),
            [row[k] for k in cols])
        rid = cur.lastrowid
        if _fts:
            try:
                c.execute("INSERT INTO fts(rowid, request, code, app) "
                          "VALUES (?,?,?,?)",
                          (rid, row["request"] or "", row["code"] or "",
                           row["app"] or ""))
            except sqlite3.OperationalError:
                pass
        c.commit()
        return rid
    finally:
        c.close()


def latest_for(app: str, ip: str, who: str = "") -> int | None:
    """The row an update is an update OF.

    **BY ACCOUNT WHERE THERE IS ONE, AND BY IP WHERE THERE IS NOT.**
    There ARE accounts now — friend requires a TULIP WORLD sign-in, and
    the request carries the token — so the lineage of somebody's `ball`
    follows THEM: the same person on a phone hotspot and then on their
    home wifi is one chain, and two people behind one router are two.
    The IP was never a claim about identity and it is the fallback for
    exactly that reason.
    """
    c = _conn()
    try:
        if who:
            r = c.execute(
                "SELECT id FROM gen WHERE app=? AND who=? AND ok=1 "
                "ORDER BY id DESC LIMIT 1", (app, who)).fetchone()
        else:
            r = c.execute(
                "SELECT id FROM gen WHERE app=? AND ip=? AND ok=1 "
                "ORDER BY id DESC LIMIT 1", (app, ip)).fetchone()
        return r["id"] if r else None
    finally:
        c.close()


def _col(r: sqlite3.Row, name: str, default=None):
    """A column an OLDER database file may not have yet.

    `sqlite3.Row` RAISES for a name it does not carry rather than
    answering None, so a reader that runs against a file written before
    the matching ALTER — a rollback, a copied-down database, a boot that
    half-finished — would take the dashboard down over a column that is
    only ever nice to have.
    """
    try:
        return r[name]
    except (IndexError, KeyError):
        return default


def _public(r: sqlite3.Row) -> dict:
    """A row as anybody may see it — no IP, ever."""
    return {"id": r["id"], "ts": r["ts"], "app": r["app"],
            "request": r["request"], "kind": r["kind"], "ok": bool(r["ok"]),
            "note": r["note"], "parent": r["parent"],
            "assets": json.loads(r["assets"] or "[]"),
            "lines": (r["code"] or "").count("\n")}


def recent(limit: int = 50, admin: bool = False) -> list[dict]:
    c = _conn()
    try:
        rows = c.execute("SELECT * FROM gen ORDER BY id DESC LIMIT ?",
                         (max(1, min(limit, 500)),)).fetchall()
        out = []
        for r in rows:
            d = _public(r)
            if admin:
                d["ip"] = r["ip"]
                # ADMIN-ONLY, beside the IP and for a related reason. A
                # name on the board is already public — it is on every
                # file and every chat line — but WHAT SOMEBODY ASKED
                # FRIEND FOR is not, and `_public` is the corpus view
                # that anybody can read.
                d["who"] = _col(r, "who")
                d["why"] = r["why"]
                d["secs"] = r["secs"]
                d["model"] = r["model"]
                d["stop"] = _col(r, "stop")
                d["tokens"] = json.loads(r["tokens"] or "{}")
            out.append(d)
        return out
    finally:
        c.close()


def get(rid: int, admin: bool = False) -> dict | None:
    c = _conn()
    try:
        r = c.execute("SELECT * FROM gen WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        d = _public(r)
        d["files"] = json.loads(r["files"] or "{}")
        if admin:
            d["who"] = _col(r, "who")
        # WHAT THE MODEL ACTUALLY SENT, when it sent a change rather
        # than a rewrite. Reading a 216-line file to find the two
        # lines that moved is not reviewing the answer, it is doing
        # the diff by eye.
        d["edits"] = _col(r, "edits")
        # WHAT WENT IN. The dashboard showed the answer in full and the
        # question as one line of `request`, so the CONTEXT — the code
        # being changed, which pictures the folder had — was invisible,
        # and that context is most of what decides whether an answer was
        # any good. An older row simply has none.
        d["sent"] = _col(r, "sent")
        # ...AND WHAT CAME BACK, verbatim. `code` and `files` are what
        # was DERIVED from this, and a generation that comes back short
        # cannot be read backwards through that derivation: whether the
        # fence was left open says whether the answer was cut off or the
        # model closed it and stopped, and only the answer itself has
        # that in it. `stop` is the same question in one word.
        d["answer"] = _col(r, "answer")
        d["stop"] = _col(r, "stop")
        d["secs"] = r["secs"]
        d["tokens"] = json.loads(r["tokens"] or "{}")
        if admin:
            d["ip"] = r["ip"]
            d["why"] = r["why"]
        return d
    finally:
        c.close()


def search(q: str, limit: int = 30) -> list[dict]:
    """What the app store will ask. Successful apps only.

    A failed generation is worth keeping and is not worth offering
    somebody as a thing to run.
    """
    q = (q or "").strip()
    if not q:
        return recent(limit)
    c = _conn()
    try:
        lim = max(1, min(limit, 100))
        if _fts:
            try:
                rows = c.execute(
                    "SELECT gen.* FROM fts JOIN gen ON gen.id = fts.rowid "
                    "WHERE fts MATCH ? AND gen.ok = 1 "
                    "ORDER BY gen.id DESC LIMIT ?", (q, lim)).fetchall()
                return [_public(r) for r in rows]
            except sqlite3.OperationalError:
                pass          # a malformed MATCH: fall through to LIKE
        like = "%" + q.replace("%", "") + "%"
        rows = c.execute(
            "SELECT * FROM gen WHERE ok=1 AND (request LIKE ? OR app LIKE ? "
            "OR code LIKE ?) ORDER BY id DESC LIMIT ?",
            (like, like, like, lim)).fetchall()
        return [_public(r) for r in rows]
    finally:
        c.close()


def stats() -> dict:
    c = _conn()
    try:
        r = c.execute("SELECT COUNT(*) n, SUM(ok) ok, COUNT(DISTINCT ip) ips,"
                      " COUNT(DISTINCT who) whos, "
                      "AVG(secs) secs FROM gen").fetchone()
        day = c.execute("SELECT COUNT(*) n FROM gen WHERE ts > ?",
                        (int((time.time() - 86400) * 1000),)).fetchone()
        return {"total": r["n"] or 0, "ok": r["ok"] or 0,
                # TWO COUNTS OF "PEOPLE", because they mean different
                # things and one of them decays: `ips` is households
                # minus whatever `prune` has already blanked, `accounts`
                # is who actually signed in and does NOT decay. The old
                # key keeps its name so the dashboard's fallback view
                # goes on working.
                "people": r["ips"] or 0, "accounts": r["whos"] or 0,
                "mean_secs": round(r["secs"] or 0, 1),
                "today": day["n"] or 0, "durable": durable(),
                "boots": boots()}
    finally:
        c.close()


def prune() -> int:
    """Blank IPs older than FRIEND_IP_DAYS. Returns how many.

    The rows stay — what was asked for and what came back is the point
    of keeping any of this. Only the part that identifies a household
    goes, and it goes on a clock rather than when somebody remembers.
    """
    if IP_DAYS <= 0:
        return 0
    cut = int((time.time() - IP_DAYS * 86400) * 1000)
    c = _conn()
    try:
        cur = c.execute("UPDATE gen SET ip=NULL WHERE ip IS NOT NULL AND ts<?",
                        (cut,))
        c.commit()
        return cur.rowcount
    finally:
        c.close()
