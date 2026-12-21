"""TULIP WORLD's mirror into a Discord channel: every chat line, every
upload (with its description and picture), every leaderboard comment
and each score that takes the top of a game's table.

ONE WAY, AND BEST EFFORT. Nothing here may fail or slow a request: a
caller hands over a few values and returns, and one worker thread does
the talking. Discord being down, slow or rate-limiting costs a post and
nothing else, and a full queue drops rather than grows.

OFF UNLESS BOTH VARIABLES ARE SET -- `WORLD_DISCORD_BOT_TOKEN` and
`WORLD_DISCORD_CHANNEL_ID` -- so a local run and every test post nowhere.

**NOBODY ON THE BOARD CAN PING THE SERVER.** Everything posted is text
somebody typed into a Tulip, so every message carries
`allowed_mentions: {"parse": []}`: an `@everyone` in a chat line arrives
as the eleven characters it is.

**AN UPLOAD WAITS FOR ITS PICTURE.** The file, its icon and its
screenshot are three requests (world_api.py's header says why), so the
post is held until the screenshot lands or `UPLOAD_WAIT` seconds pass,
whichever is first -- most uploads have no screenshot at all.

**A SCORE AND A COMMENT ARE DIFFS.** The kv drawer is rewritten
wholesale by whoever just played, so what is new is what differs from
the value it replaced: a name whose number changed in any key starting
`high_scores`, and the entries added to the end of `comments`.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid

TOKEN = os.getenv("WORLD_DISCORD_BOT_TOKEN", "")
CHANNEL = os.getenv("WORLD_DISCORD_CHANNEL_ID", "")
API = "https://discord.com/api/v10"
UPLOAD_WAIT = float(os.getenv("WORLD_DISCORD_UPLOAD_WAIT", "25"))
MAX_TEXT = 1800                # Discord's ceiling is 2000 a message
MAX_PER_WRITE = 5              # posts one kv write may cause

_q: "queue.Queue" = queue.Queue(maxsize=200)
_worker = None
_lock = threading.Lock()
_pending: dict = {}            # item id -> Timer, uploads awaiting a shot


def enabled() -> bool:
    return bool(TOKEN and CHANNEL)


def _clip(s, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _num(v) -> str:
    if isinstance(v, float) and v != int(v):
        return ("%.3f" % v).rstrip("0").rstrip(".")
    try:
        return "{:,}".format(int(v))
    except (TypeError, ValueError, OverflowError):
        return _clip(v, 40)


# ------------------------------------------------------------ sending

def _multipart(payload: dict, files: list) -> tuple:
    edge = "tulip" + uuid.uuid4().hex
    out = [b"--" + edge.encode(),
           b'Content-Disposition: form-data; name="payload_json"',
           b"Content-Type: application/json", b"",
           json.dumps(payload).encode()]
    for i, (name, data) in enumerate(files):
        out += [b"--" + edge.encode(),
                ('Content-Disposition: form-data; name="files[%d]"; '
                 'filename="%s"' % (i, name)).encode(),
                b"Content-Type: image/png", b"", data]
    out += [b"--" + edge.encode() + b"--", b""]
    return b"\r\n".join(out), "multipart/form-data; boundary=" + edge


def _send(payload: dict, files: list) -> None:
    """One message. Replaced by the tests; everything above it is pure."""
    payload = dict(payload, allowed_mentions={"parse": []})
    if files:
        body, ctype = _multipart(payload, files)
    else:
        body, ctype = json.dumps(payload).encode(), "application/json"
    for _try in range(2):
        req = urllib.request.Request(
            "%s/channels/%s/messages" % (API, CHANNEL), data=body,
            method="POST",
            headers={"Authorization": "Bot " + TOKEN,
                     "Content-Type": ctype,
                     "User-Agent": "DiscordBot (https://tulip.computer, 1)"})
        try:
            urllib.request.urlopen(req, timeout=15).read()
            return
        except urllib.error.HTTPError as e:
            if e.code != 429:
                print("worlddiscord: HTTP %d %s" % (e.code,
                                                    e.read()[:200]))
                return
            try:
                wait = float(json.loads(e.read()).get("retry_after", 2))
            except (ValueError, TypeError):
                wait = 2.0
            time.sleep(min(wait, 10) + 0.1)
        except Exception as e:              # a post is never worth a crash
            print("worlddiscord: %r" % (e,))
            return


def _run() -> None:
    while True:
        payload, files = _q.get()
        try:
            _send(payload, files)
        except Exception as e:
            print("worlddiscord: %r" % (e,))
        time.sleep(1.1)                     # under 5 messages / 5 s


def _post(payload: dict, files: list | None = None) -> None:
    global _worker
    if not enabled():
        return
    with _lock:
        if _worker is None:
            _worker = threading.Thread(target=_run, daemon=True,
                                       name="worlddiscord")
            _worker.start()
    try:
        _q.put_nowait((payload, files or []))
    except queue.Full:
        pass


# ------------------------------------------------------------- events

def chat(name: str, text: str) -> None:
    _post({"content": "**%s**: %s" % (_clip(name, 60),
                                      _clip(text, MAX_TEXT))})


def upload(item_id: int, load) -> None:
    """An item landed. `load(item_id)` -> (item dict or None, icon bytes
    or None, shot bytes or None), called LATER on a timer thread, so it
    reads the row as it stands once the pictures have had their chance."""
    if not enabled():
        return
    t = threading.Timer(UPLOAD_WAIT, _flush, (item_id, load))
    t.daemon = True
    with _lock:
        _pending[item_id] = t
    t.start()


def shot(item_id: int, load) -> None:
    """The screenshot is the last thing an upload sends: post now."""
    with _lock:
        t = _pending.get(item_id)
    if t is not None:
        t.cancel()
        _flush(item_id, load)


def _flush(item_id: int, load) -> None:
    with _lock:
        if _pending.pop(item_id, None) is None:
            return                          # already posted
    try:
        it, icon, pic = load(item_id)
    except Exception as e:
        print("worlddiscord: %r" % (e,))
        return
    if not it:
        return                              # deleted while it waited
    what = "app" if it.get("app") else (
        "folder" if it.get("kind") == "folder" else "file")
    kb = max(1, int(it.get("bytes") or 0) // 1024)
    embed = {"title": _clip(it.get("name", "?"), 200),
             "description": _clip(it.get("descr") or "", MAX_TEXT),
             "color": 0x8E44AD,
             "footer": {"text": "%s, %s KB" % (what, _num(kb))}}
    files = []
    if pic:
        files.append(("shot.png", pic))
        embed["image"] = {"url": "attachment://shot.png"}
    if icon:
        files.append(("icon.png", icon))
        embed["thumbnail"] = {"url": "attachment://icon.png"}
    _post({"content": "**%s** uploaded a new %s" % (
        _clip(it.get("owner", "?"), 60), what), "embeds": [embed]}, files)


def kv(app: str, key: str, old_raw, new_raw: str, who: str) -> None:
    """A kv write. `old_raw` is the JSON text it replaced, or None."""
    if not enabled():
        return
    try:
        new = json.loads(new_raw)
        old = json.loads(old_raw) if old_raw else None
    except ValueError:
        return
    game = _clip(app, 60)
    if key == "comments" and isinstance(new, list):
        seen = set()
        for c in old if isinstance(old, list) else []:
            if isinstance(c, dict):
                seen.add((c.get("who"), c.get("text"), c.get("ts")))
        fresh = [c for c in new if isinstance(c, dict) and c.get("text")
                 and (c.get("who"), c.get("text"), c.get("ts")) not in seen]
        for c in fresh[-MAX_PER_WRITE:]:
            _post({"content": "**%s** on **%s**: %s" % (
                _clip(c.get("who") or who, 60), game,
                _clip(c["text"], MAX_TEXT))})
    elif key.startswith("high_scores") and isinstance(new, dict):
        was = old if isinstance(old, dict) else {}
        table = key[len("high_scores"):].strip("_")
        where = game + (" (%s)" % _clip(table, 40) if table else "")
        # ONLY A SCORE THAT TAKES THE TOP OF THE TABLE is news. The table
        # is name -> that person's best, so every game anybody improves
        # on changes a row, and announcing each row was a message per
        # game of solitaire won (its score is a count of wins: 1, 2, 3).
        # Higher is better on every table there is; a game that ranks
        # the other way would need to say so in its key.
        def num(v):
            return (not isinstance(v, bool)) and isinstance(v, (int, float))
        top = max([v for v in was.values() if num(v)], default=None)
        best = None
        for name, v in new.items():
            if not num(v) or not v or was.get(name) == v:
                continue
            if top is not None and v <= top:
                continue
            if best is None or v > best[1]:
                best = (name, v)
        if best is not None:
            _post({"content": "\U0001F3C6 **%s** has the new high score "
                              "in **%s**: **%s**" % (_clip(best[0], 60),
                                                     where, _num(best[1]))})
