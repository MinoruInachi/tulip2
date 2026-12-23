"""Tulip Friend: the API that writes Tulip apps.

    POST /api/friend/generate   {request, app, files?}  -> {files, note}
    GET  /api/friend/apps                               -> the shipped list
    GET  /api/friend/apps/{name}                        -> one app's source
    GET  /health

ONE SHOT, NO CONVERSATION. The client sends a sentence and gets an app;
if it is wrong the next sentence fixes it, with the code that came back
sent along as context. There is no session, nothing to expire, and
nothing to resume — which is also why the client can be a MicroPython
app on a device with 6 MiB of filesystem.

The shape of the generation loop is lifted from tulipcc's AMYboard sketch
generator, because it is proven and the problem is the same: an agentic
tool loop over REAL project source (see reference.py) beats one blind
completion by a mile, and a rolling prompt-cache breakpoint keeps the
loop's re-sent history at ~0.1x on later turns instead of full price.

WHY THIS LIVES IN THE TULIP2 REPO rather than as another endpoint on
tulipcc's server: the corpus is this repo. The generator's idea of the
API and the machine's actual API are then the same commit, with no sync
step to go stale — and nothing private has to be published to a public
repo to make it work.
"""

from __future__ import annotations

import ast
import base64
import io
import os
import json
import re
import time
import tokenize
import urllib.request
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import adminauth
import assets
import prompt as prompt_mod
import reference
import store
from pathlib import Path

HERE = Path(__file__).resolve().parent

def _key() -> str:
    """The Anthropic key, under whatever name it was set.

    Four names because there are four places it comes from: this
    service's own (`FRIEND_API_KEY`), the SDK's default
    (`ANTHROPIC_API_KEY`), tulipcc's server (`CLAUDE_API_KEY`), and what
    was actually in the .env on the bench (`CLAUDE_KEY`). Accepting all
    of them costs one line; failing with "not configured" because the
    key is spelled differently costs an afternoon.
    """
    for name in ("FRIEND_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY",
                 "CLAUDE_KEY"):
        v = os.getenv(name, "").strip()
        if v:
            return v
    return ""


API_KEY = _key()
MODEL = os.getenv("FRIEND_MODEL", "claude-sonnet-5-6")
# AN APP CAN OUTGROW ONE ANSWER, and 8000 was not enough for the apps
# people are now building. `trippy` is 379 lines and the protocol asks
# for the WHOLE file every turn, so a one-line change cost a full
# rewrite: measured three failures in one day at ~15,500 output tokens
# apiece — the first call and the corrective retry each running to the
# ceiling — and the person waited 110-134 seconds to be told the answer
# was empty.
#
# 16000 is the ceiling for a NON-STREAMING request; past roughly that,
# the SDK's own guidance is to stream or risk an HTTP timeout, and this
# path does not stream. The real fix is not to rewrite the file at all —
# see EDIT_MIN_LINES — and this is the backstop for the first
# generation, which has nothing to edit.
#
# AND THIS NUMBER IS NOT WHAT IT WAS WHEN IT WAS WRITTEN. On this model
# adaptive thinking is ON BY DEFAULT and its tokens come OUT OF THIS
# BUDGET — measured on one reprint of an 873-line app, 11,443 of the
# 16,000 went to thinking, leaving ~4,500 for a file that needs ~9,000.
# So a request that fitted before the model moved under it can now stop
# at `max_tokens` partway through, which is the hole the stop_reason
# check in generate() exists to catch.
#
# RAISING IT IS NOT THE FIX, and that was measured too rather than
# assumed: at 32,000 with streaming the same reprint stopped at
# `end_turn` with 20,000 tokens unspent, and lowering `effort` to `low`
# (228 thinking tokens) landed on the identical line. **Eight whole-file
# reprints of that app produced eight incomplete files** — the model
# stops reprinting around 628 of 873 lines whatever the budget. What
# works is not reprinting: the same repair asked for as EDITS came back
# complete and valid 3/3, in 256 characters. Hence `edits=want_edits` on
# the re-ask below; the budget was never the lever.
MAX_TOKENS = int(os.getenv("FRIEND_MAX_TOKENS", "16000"))
# low / medium / high / xhigh / max, or empty for the model's own default
# (high on Sonnet 5, medium on Sonnet 5.6). Medium was compared with high
# on twelve requests, 2026-12-23: as good, a third quicker and a fifth
# cheaper.
EFFORT = os.getenv("FRIEND_EFFORT", "medium")
# Over this many lines, an existing file is CHANGED rather than
# rewritten. Under it, a whole-file rewrite is small enough that the
# edit protocol's one failure mode — a SEARCH block that does not match
# — costs more than it saves.
EDIT_MIN_LINES = int(os.getenv("FRIEND_EDIT_MIN_LINES", "60"))
# HOW LONG SOMEBODY WAITS IS A FEATURE — six turns of search/read once
# measured 40 s end to end from iOS Safari, which is why this was cut to
# four. It is back to six because the cap is a CEILING, not a target: a
# UI request stops at two or three lookups on its own, so the everyday
# answer stays fast, and the requests that genuinely spend five or six
# are the SOUND ones — where the alternative is a confidently wrong
# amy.send() that plays nothing, and the user pays a whole round trip
# (a minute, and some trust) to report the silence. Measured from the
# generation log: "add a high hat sound" followed by "the high hat
# sound is not playing" is two generations where one slower one would
# have done.
MAX_TOOL_TURNS = int(os.getenv("FRIEND_MAX_TOOL_TURNS", "6"))
MAX_REQUEST_CHARS = int(os.getenv("FRIEND_MAX_REQUEST_CHARS", "600"))
# A REPAIR IS NOT A SENTENCE, and the cap above is about a sentence. A
# repair request carries a TRACEBACK — two thousand characters of
# machine output whose length nobody chose — so measuring it against
# "one or two sentences" rejects the one request that most needs to go
# through. Reported from a Tulip: `fix` at the prompt answered "That is
# too long - one or two sentences", which reads as a complaint about a
# sentence the person never wrote. The client caps its traceback at
# 2000; this is that plus the sentence wrapped round it, with room.
MAX_REPAIR_CHARS = int(os.getenv("FRIEND_MAX_REPAIR_CHARS", "4000"))
# A FILE OVER THE CAP IS REFUSED, NEVER TRUNCATED. This was a silent
# [:24000] slice for a while, and what that does to an app in edit mode
# is vicious: the model reads a file with no end, the edits are applied
# against the same chopped base, and the answer handed back is the
# person's app minus its last lines — the final `.present()` included,
# so the smoke check fails on an app they watched work yesterday. When
# the cut lands on valid syntax (it did: `return self.handle_spl`)
# nothing even fails to compile; the tail of the game is simply gone,
# and every subsequent edit re-chops whatever the person put back.
# world_api's rule, learned again: a silently truncated file is a
# corrupt app somebody gets back. 100k chars is ~25k tokens, small
# against the model's context and far past any app friend has written.
MAX_FILE_CHARS = int(os.getenv("FRIEND_MAX_FILE_CHARS", "100000"))
# ...AND THE FOLDER HAS A TOTAL, which is the bound that was actually
# missing. Eight files at the per-file cap is 800k chars — around 200k
# tokens, the whole context — so "each file is under 100k" does not on
# its own promise a request that can be answered at all.
#
# It exists because the per-file slice went away and something has to
# hold the other end. What it REPLACES is a silent `[:24000]` on every
# companion, and that number was never a decision about source: it is
# `reference.MAX_READ_CHARS`, the cap on the model READING DOCS through
# a tool, chosen for latency across four tool turns and then copied
# here. reference.py's own comment says why that was the wrong thing to
# copy — "the model never knows what it did not see, which is the worst
# shape a truncation can have" — and a companion cut in half is that
# exact bug with a subtler symptom: the model reads a library with no
# end and then either calls an API whose second half it never saw or
# reinvents it, which is what read_app exists to prevent.
#
# So one rule for everything a person sends: WHOLE, or REFUSED WITH A
# NUMBER. 150k is ~40k tokens and friend's biggest app is rally at 39k,
# so it is generous for anything real and far inside the context.
MAX_FOLDER_CHARS = int(os.getenv("FRIEND_MAX_FOLDER_CHARS", "150000"))

# Rate limits, per IP and overall, in a 24h window. This is somebody's
# API bill: the global cap is the one that matters, because a per-IP cap
# alone stops one person and not a hundred.
# WHO IS ASKING, resolved against TULIP WORLD.
#
# friend has required a world sign-in since the gate went in, and that
# gate is entirely CLIENT-SIDE: it reads a pref on the device, and the
# token never left the machine. So the requirement was a convention
# rather than a fact, the log had no idea who anybody was, and the only
# handle on a person was an IP that `prune` deliberately blanks after a
# month.
#
# The client sends its token in `X-World-Token` — the header worldnet
# already uses — and this asks the world service who that is. A NAME
# comes back and goes in the row; the token is never stored, never
# logged, and never leaves this function.
WORLD_URL = os.getenv("WORLD_URL",
                      "https://tulip-world-production.up.railway.app")
# ...AND WHETHER A SIGN-IN IS REQUIRED, which is deliberately OFF.
# Turning it on refuses every Tulip that has not updated, and the
# client's own gate already stops the honest ones — so this is the
# switch to flip once the fleet has caught up, not a default to impose
# on somebody mid-generation.
REQUIRE_WORLD = os.getenv("FRIEND_REQUIRE_WORLD", "") in ("1", "true", "yes")
# How long a resolved token is believed. A generation is 20-70 seconds,
# so one 100 ms lookup is nothing — but a cache keeps friend's traffic
# off world's rate limiter, and five minutes is short enough that
# signing out is felt.
WORLD_CACHE_S = int(os.getenv("FRIEND_WORLD_CACHE_S", "300"))

PER_IP_PER_DAY = int(os.getenv("FRIEND_PER_IP_PER_DAY", "40"))
GLOBAL_PER_DAY = int(os.getenv("FRIEND_GLOBAL_PER_DAY", "600"))

# ONE SECRET FOR BOTH SERVICES NOW. `adminauth` prefers
# TULIP2_ADMIN_TOKEN and falls back to this service's own old variable,
# so a deploy that lands before the new one is set is not locked out.
# See server/adminauth.py.
ADMIN_ENV_FALLBACK = "FRIEND_ADMIN_TOKEN"

app = FastAPI(title="Tulip Friend")


@app.on_event("startup")
def _startup() -> None:
    store.setup()
    n = store.prune()
    print("[friend] store %s (%s, boot %d), %d ip%s aged out"
          % (store.DB, "durable" if store.durable() else "EPHEMERAL — no "
             "volume mounted, a redeploy will lose it", store.boots(), n,
             "" if n == 1 else "s"), flush=True)

# THE WEB BUILD IS A BROWSER, and a browser will not call another origin
# unless the server says it may. Tulip on the device and on the desktop
# uses sockets and never sees this; the same app running in a tab is
# blocked before the request is sent, with the failure appearing in the
# JS console rather than anywhere Tulip can print it. So: allow any
# origin, which is right for this API — it holds no session, sets no
# cookie and has nothing to steal with one, so the thing CORS protects
# against does not exist here. The rate limit is what protects the bill.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,     # ...and with "*" it could not be True anyway
    allow_methods=["GET", "POST", "OPTIONS"],
    # X-World-Token as well as Content-Type: a browser
    # preflight refuses a header it was not told about, and the
    # dashboard and any web Tulip both post from one.
    allow_headers=["Content-Type", "X-World-Token"],
)

# In-memory rather than a database: one process, and a restart forgiving
# everyone their quota is a smaller problem than a dependency. If this
# ever runs on more than one worker it needs a real store, and the
# global cap is what will silently stop being global.
_calls: list[tuple[float, str]] = []


def _admin(request: Request) -> bool:
    """Is this the operator? One implementation, shared with world — see
    server/adminauth.py for the two ways a caller may present the key."""
    return adminauth.is_admin(request, ADMIN_ENV_FALLBACK)


def _need_admin(request: Request) -> None:
    """403 rather than a Basic challenge. THE PANEL NEVER ARRIVES HERE
    DIRECTLY: it is served by the world service and reaches these reads
    through a server-side proxy, so every caller of this is a script,
    and a script handed a challenge it cannot answer just retries."""
    adminauth.require(request, ADMIN_ENV_FALLBACK)


_world_seen: dict[str, tuple[float, str]] = {}


def world_name(token: str) -> str:
    """The TULIP WORLD account a token belongs to, or "".

    An HTTP hop to the other service rather than a shared database,
    because they ARE other services: one volume each, one process each,
    and world's `person` table is not this container's to open. The one
    route that answers this is `/api/world/me`, which is gated on the
    very token being offered — so friend learns a name and nothing else,
    and cannot learn one without being handed the credential.

    **A FAILURE IS ANONYMOUS, NOT AN ERROR.** World being slow or down
    must not take friend down with it: an unresolved token means the row
    is logged without a name, exactly as every row before this was. That
    is also why the timeout is short — a generation is a minute of
    somebody's time and none of it should be spent here.
    """
    if not token:
        return ""
    hit = _world_seen.get(token)
    if hit and time.time() - hit[0] < WORLD_CACHE_S:
        return hit[1]
    name = ""
    try:
        req = urllib.request.Request(WORLD_URL + "/api/world/me",
                                     headers={"X-World-Token": token})
        with urllib.request.urlopen(req, timeout=6) as r:
            name = (json.loads(r.read()).get("name") or "")[:120]
    except Exception as exc:                       # noqa: BLE001
        print("[friend] could not resolve a world token: %r" % (exc,))
    # CACHED EVEN WHEN IT FAILED, and only for a moment. Without this a
    # world outage becomes one six-second wait per request; with a long
    # TTL a signed-in person would look anonymous for five minutes after
    # a blip.
    _world_seen[token] = (time.time() if name else time.time()
                          - WORLD_CACHE_S + 20, name)
    if len(_world_seen) > 2000:
        _world_seen.clear()          # a session cache, not a database
    return name


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _count(ip: str) -> tuple[int, int]:
    cut = time.time() - 24 * 3600
    while _calls and _calls[0][0] < cut:
        _calls.pop(0)
    return sum(1 for _, a in _calls if a == ip), len(_calls)


# ------------------------------------------------------------ extraction

_FENCE = re.compile(r"```(\w*)[ \t]*\n(.*?)```", re.S)


_EDIT = re.compile(
    r"<{5,9} SEARCH[ \t]*\n(.*?)\n?={5,9}[ \t]*\n(.*?)\n?>{5,9} REPLACE",
    re.S)


def parse_edits(raw: str) -> list[tuple[str, str]]:
    """SEARCH/REPLACE blocks out of an answer. -> [(find, put), ...]

    **THE PROTOCOL EXISTS BECAUSE THE WHOLE FILE WAS THE OUTPUT.** Asking
    a model to reprint 379 lines to change one of them is what made a
    turn cost ~6000 output tokens, run for two minutes, and then fail
    against the token ceiling — output is 76% of this service's bill and
    almost all of it was retyping code that did not change.

    Deliberately the shape everything else uses (git conflict markers,
    aider, this repo's own editor), because it is the shape the model
    has seen most: an exact slice of the file, then what replaces it.
    The marker run is 5..9 characters so a model that writes six or
    eight of them is not punished for it, and the trailing newline
    before each marker is optional so an empty REPLACE (a deletion) is
    expressible.
    """
    return [(m.group(1), m.group(2)) for m in _EDIT.finditer(raw or "")]


def apply_edits(original: str, edits: list[tuple[str, str]]) -> tuple[str, str]:
    """Apply them in order. -> (new_text, complaint) — one or the other.

    **EXACT, AND UNIQUE.** No fuzzy matching, no whitespace tolerance, no
    "nearest line" fallback: a SEARCH that matches twice is ambiguous and
    a SEARCH that matches zero times is a model that did not read the
    file it was given. Both are refused, by name, so the retry can say
    which block was wrong — and a silently mis-applied edit is a corrupt
    app that compiles, which is far worse than a failed one.

    Order matters and is honoured: a later block may legitimately search
    text that an earlier one just introduced.
    """
    if not edits:
        return "", "no edits in the answer"
    text = original
    for i, (find, put) in enumerate(edits, 1):
        if not find:
            return "", "edit %d has an empty SEARCH block" % i
        n = text.count(find)
        if n == 0:
            return "", ("edit %d does not match the file: %r"
                        % (i, find[:120]))
        if n > 1:
            return "", ("edit %d matches %d places — include enough "
                        "surrounding lines to make it unique: %r"
                        % (i, n, find[:120]))
        text = text.replace(find, put, 1)
    return text, ""


def edits_text(edits: list[tuple[str, str]]) -> str:
    """The blocks back as text, for the log and the dashboard.

    Rebuilt from the parsed pairs rather than sliced out of the answer,
    so what is stored is exactly what was APPLIED — an answer's prose,
    its assets block and any near-miss the retry replaced are not part
    of the change and should not be shown as though they were.
    """
    return "\n".join("<<<<<<< SEARCH\n%s\n=======\n%s\n>>>>>>> REPLACE"
                     % (find, put) for find, put in edits)


def check_files(files: dict[str, str] | None) -> None:
    """What the folder is allowed to be. Raises HTTPException, or not.

    **EVERY LIMIT HERE REFUSES AND NAMES ITS NUMBER**, because nothing
    downstream truncates any more and this is the only thing standing
    between a folder and the model's context. That is the whole lesson
    of `MAX_FILE_CHARS`: a person can act on "that is 168k against a
    150k cap" and cannot act on an app that silently came back short.

    Its own function so a test can call it — the alternative is a
    request object, a body model and a live model call to find out
    whether an oversized folder is refused.
    """
    if not files:
        return
    if len(files) > 8:
        raise HTTPException(status_code=400, detail="Too many files")
    for k, v in files.items():
        if len(v or "") > MAX_FILE_CHARS:
            raise HTTPException(
                status_code=400,
                detail="%s is too big to send (%d chars against a "
                       "%d cap) - split the app into more files"
                       % (k, len(v), MAX_FILE_CHARS))
    # ...AND THE FOLDER AS A WHOLE, which is the bound that was missing.
    # "Split the app into more files" is what the message above tells
    # somebody to do, so the per-file cap can be satisfied by a folder
    # that is still too big to answer — eight of them is 800k chars.
    total = sum(len(v or "") for v in files.values())
    if total > MAX_FOLDER_CHARS:
        raise HTTPException(
            status_code=400,
            detail="that folder is %d characters against a %d cap - "
                   "move what the app does not need out of it"
                   % (total, MAX_FOLDER_CHARS))


def resolve_answer(raw: str, base: str,
                   want_edits: bool) -> tuple[str, str, str, str]:
    """An answer -> (code, manifest, note, complaint).

    A WHOLE FILE ALWAYS WINS, even when edits were asked for: the
    protocol tells the model to send one when the change is too large to
    edit, and a model that rewrites anyway has still answered the
    question. Edits are only consulted when there is no code block —
    which is also what makes this safe to run unconditionally.

    `complaint` is set only when edits were found and would not apply.
    That is a different failure from "no code in the answer" and gets a
    different retry: the block that did not match, by name, and a
    request for the whole file instead.
    """
    code, manifest, note = split_answer(raw)
    if code or not want_edits:
        return code, manifest, note, ""
    edits = parse_edits(raw)
    if not edits:
        return "", manifest, note, ""
    new, why = apply_edits(base, edits)
    if why:
        return "", manifest, note, why
    return new, manifest, note, ""


def split_answer(raw: str) -> tuple[str, str, str]:
    """-> (code, assets_manifest, note).

    Fenced blocks by LANGUAGE tag, and the largest python block wins:
    a model that shows a two-line snippet before the real file would
    otherwise have the snippet taken as the app.
    """
    code, manifest = "", ""
    best = 0
    for lang, body in _FENCE.findall(raw or ""):
        tag = (lang or "").lower()
        if tag in ("assets", "asset"):
            manifest = body
        elif tag in ("python", "py", ""):
            if len(body) > best:
                best, code = len(body), body
    if not code:
        # AN UNCLOSED FENCE IS THE COMMON FAILURE, not a missing one.
        # A model that runs out of tokens mid-file stops with the
        # opening ```python and no closing one, and the regex above
        # needs both — so a perfectly good (if truncated) answer reads
        # as "no code in the answer", which is what a person sees when
        # they ask for something big. Take everything after the last
        # opening fence and let validation judge it: a truncated file
        # usually fails to parse and gets the corrective retry, which is
        # the right outcome, but one that merely lost its trailing
        # newline is fine and would have been thrown away.
        # THE TAG IS MANDATORY HERE, and that is the whole guard. It was
        # optional — `(?:python|py)?` — which means this also matches a
        # CLOSING fence, since a closing ``` is likewise three backticks
        # and a newline. So an answer whose code block closed normally
        # and was followed by a sentence handed that SENTENCE back as the
        # app, and it failed to compile at line 1.
        #
        # Reported from the bench as
        #   the code does not parse: line 1, invalid syntax --
        #   'Circles now bounce off both paddles without changing the score.'
        # which is the note, not the program. An opening fence carries a
        # language and a closing one never does, so requiring it tells
        # them apart exactly.
        m = re.search(r"```(?:python|py)[ \t]*\n(.*)$", raw or "", re.S)
        if m and "```" not in m.group(1):
            code = m.group(1)
    if not code:
        # no fences at all: if it parses as Python, take the whole thing
        stripped = (raw or "").strip()
        if stripped and not stripped.startswith("#!"):
            try:
                compile(stripped, "<app>", "exec")
                code = stripped
            except SyntaxError:
                code = ""
    note = ""
    m = re.search(r"^NOTE:\s*(.+)$", raw or "", re.M)
    if m:
        note = m.group(1).strip()[:120]
    return code.strip("\n"), manifest, note


# ------------------------------------------------------------ validation

# What an app may import. Not a security boundary — the code runs on the
# user's own machine and they can edit it — but a way to catch a model
# reaching for a module this MicroPython does not have, which is a
# traceback at launch and a confusing one.
KNOWN = {
    "surfer", "ui", "synth", "midi", "amy", "appdata", "appicon", "task",
    "net", "clock", "fs", "prefs", "pysh", "wifi", "time", "math",
    "random", "sys", "os", "gc", "json", "struct", "array", "micropython",
    # the app's own pictures, and the animated-PNG format under it
    "art", "anim",
    # the C compiler on the machine (c_guidance.md)
    "cc", "c_cc",
    # NOT "assets". It was here when the server wrote an assets.py of
    # PNG byte literals beside the app; nothing writes one now, so
    # `import assets` is an ImportError on the first frame. An app
    # written BEFORE the change still imports it and still has the file
    # — that is what `also` is for, and it keeps working.
}

_FROM = re.compile(r"^\s*from\s+([A-Za-z_][A-Za-z0-9_.]*)", re.M)
_IMPORT = re.compile(r"^\s*import\s+([^\n#]+)", re.M)


def folder_modules(files: dict[str, str] | None) -> set[str]:
    """The module names the app's OWN FOLDER supplies: every .py the
    client sent, by bare name. `import beats` in main.py is not a
    library this MicroPython lacks — it is the beats.py sitting beside
    it (the folder is on the import path when a folder app runs), and
    the validator refusing it is how "use the music in beats.py" dies
    with nowhere to go."""
    return {n[:-3] for n in (files or {}) if n.endswith(".py")}


def imported(code: str) -> set[str]:
    """Every top-level module name the code imports.

    `import ui, numpy` is one statement and two modules, which the
    obvious regex misses — it captures the first name and reports the
    file as clean. Found by a test that expected the opposite.
    """
    names = set(_FROM.findall(code))
    for line in _IMPORT.findall(code):
        for part in line.split(","):
            part = part.strip().split(" as ")[0].strip()
            if part:
                names.add(part)
    return {n.split(".")[0] for n in names if n}


def host_loop(code: str) -> bool:
    """Does the code LOOP on surfer.tick()?

    A tree walk rather than a grep for the same reason the init check is
    one: a grep sees the string wherever it appears, and the sentence
    "it sits in `while surfer.tick()`" is a perfectly good thing to have
    in a comment — this server's own client says it, and the test that
    validates every shipped app is what noticed. `ui.run_standalone()`
    is the sanctioned version of this loop and is not a call to tick at
    all, so it is unaffected.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.While):
            continue
        for sub in ast.walk(node.test):
            if (isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "tick"
                    and isinstance(sub.func.value, ast.Name)
                    and sub.func.value.id == "surfer"):
                return True
    return False


def unguarded_init(code: str) -> bool:
    """Does the code call `surfer.init()` where tulip would run it?

    Not a grep, because EVERY app here calls it — under the standalone
    guard, which is the documented way to run one with `micropython
    myapp.py`:

        if __name__ == "__main__":      # under tulip the screen is up
            surfer.init(W, H)

    A grep flags all 21 shipped apps, which is how this was caught: the
    test asserts they pass their own validator. So the question is where
    the call SITS, and that is a tree question — a line number inside an
    `if __name__ == "__main__"` block, at any depth.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False                      # the parse check reports that
    guarded: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        t = node.test
        if (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
                and t.left.id == "__name__"
                and len(t.comparators) == 1
                and isinstance(t.comparators[0], ast.Constant)
                and t.comparators[0].value == "__main__"):
            last = max((getattr(n, "lineno", node.lineno)
                        for n in ast.walk(node)), default=node.lineno)
            guarded.append((node.lineno, last))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "init"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "surfer"):
            continue
        if not any(a <= node.lineno <= b for a, b in guarded):
            return True
    return False


_C_WORDS = re.compile(r"\b(float|double|struct|break|continue|switch|goto|"
                      r"unsigned|long|do)\b|#\s*(define|include)")
_C_SIZED = re.compile(r"\b(?:int|short|char)\s+\w+\s*\[[^\]]*[-+*/<][^\]]*\]")
_C_PRESET = re.compile(r"\bstatic\s+(?:int|short|char)\s+\w+[^;(]*=")


def bad_c(code: str) -> str:
    """What the Tulip's C compiler would refuse in this app's C, or "".

    The compiler is on the Tulip and not here, so this is only what a
    model reaches for out of habit, told to c_guidance.md and written
    anyway: a `break` in a mandelbrot was the first."""
    if not imported(code) & {"cc", "c_cc"}:
        return ""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ""
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and re.search(r"\b(?:int|void)\s+\w+\s*\([^)]*\)\s*\{",
                              node.value)):
            continue
        src = re.sub(r"//[^\n]*|/\*.*?\*/", " ", node.value, flags=re.S)
        m = _C_WORDS.search(src)
        if m:
            word = " ".join(m.group(0).split())
            return ("its C uses `%s`, which the C compiler on the Tulip does "
                    "not have. It is integers only, and has no float, struct, "
                    "break, continue, switch, do, unsigned, long or #define. "
                    "End a loop with its condition, and use fixed point for "
                    "fractions" % word)
        m = _C_SIZED.search(src)
        if m:
            return ("its C declares `%s`: an array's size has to be one "
                    "number or one enum name, not a sum" % m.group(0))
        m = _C_PRESET.search(src)
        if m:
            return ("its C initialises a static (`%s`). They start at zero "
                    "and cannot be given a value" % m.group(0).strip())
    return ""


def validate(code: str, also: set[str] | None = None) -> tuple[bool, str]:
    """`also` is what the app being CHANGED already imported.

    A copy of parallax imports `parallax_assets` — 87 KB of baked
    scenery that ships beside it — and the validator knew only the
    library, so every change to a copied app was refused for an import
    the user already had working. What was already there is by
    definition available; the check is for a model reaching for
    something that does not exist, not for auditing what it was given.
    """
    if not code.strip():
        return False, "no code in the answer"
    try:
        compile(code, "<app>", "exec")
    except SyntaxError as exc:
        # NAME THE LINE, not just its number. "line 1, invalid syntax"
        # sent somebody to look at line 1 of the file they were shown --
        # which parses perfectly, because the file was never written:
        # what failed to compile is what the MODEL said, and on this
        # failure that is thrown away. Quoting it is the difference
        # between a fault you can see and one you have to guess at.
        lines = (code or "").split("\n")
        bad = lines[exc.lineno - 1] if 0 < (exc.lineno or 0) <= len(lines) \
            else ""
        return False, ("the code does not parse: line %s, %s%s"
                       % (exc.lineno, exc.msg,
                          (" -- %r" % bad[:80]) if bad.strip() else ""))
    # AN APP IS EITHER SHAPE. `ui.App` is the one to write and subclasses
    # rather than calling UIScreen, so testing for the constructor alone
    # would refuse every app in the style the prompt now teaches.
    if "ui.UIScreen(" not in code and not re.search(
            r"class\s+\w+\s*\(\s*ui\.App\s*\)", code):
        return False, ("it is neither a `class X(ui.App)` nor a "
                       "ui.UIScreen, so it is not a Tulip app and the "
                       "launcher will not list it")
    # AN APP THAT IS NEVER STARTED IS AN UNFINISHED FILE, and this is the
    # check that catches a TRUNCATION — which is the failure Python is
    # least able to see. A file cut off partway through a class body is
    # still perfectly good syntax: `compile()` above is happy with a
    # method that ends on an assignment, so a rewrite that lost its last
    # 245 lines validated, was written to somebody's Tulip as a success,
    # and then went up as the base for the NEXT request — so the repair
    # rounds after it were repairing an amputee, which is exactly how it
    # was reported ("cutting off the end of my code, then fixing code
    # with a bunch missing").
    #
    # `X().present()` is the last line of every app there is: measured
    # against all 30 apps in this repo that the checks above accept, 30
    # have it. It is also structurally the last thing in the file, so it
    # is the one line a truncation is guaranteed to take.
    if ".present()" not in code:
        return False, ("it never starts the app — there is no "
                       "`X().present()` at the end. If the answer was cut "
                       "off before the end, send the file again as edits "
                       "rather than as a whole rewrite")
    if host_loop(code):
        return False, ("it sits in `while surfer.tick()`. The host owns the "
                       "loop: build() builds and returns, and frame() is "
                       "called for you once a frame")
    if unguarded_init(code):
        return False, ("it calls surfer.init() outside `if __name__ == "
                       "\"__main__\":`. Under tulip the screen is already "
                       "up, and re-initialising it takes the machine down")
    # `import assets` GETS ITS OWN MESSAGE, before the generic one below.
    # It is the single likeliest wrong import there is — every app this
    # service wrote before the art became files starts with it, so it is
    # all over the model's idea of what a Tulip app looks like — and
    # "assets, which this MicroPython does not have" is true and teaches
    # nothing. Naming the replacement is what makes the one corrective
    # retry work; a model told only that it was wrong writes it again.
    #
    # Unless the app ALREADY imports it: an app generated before the
    # change still has its assets.py sitting beside main.py, and a
    # request to change the colour of something must not refuse it.
    if "assets" in imported(code) and "assets" not in (also or set()):
        return False, ("it does `import assets`, and there is no such "
                       "module. Art is PNG files in the app's folder: put "
                       "the picture in an ```assets block as "
                       "`ship.png = <kenney path> @ 48` and draw it with "
                       "`art.node(\"ship.png\", x, y)`, which plays an "
                       "animation by itself if the file is one")
    # `import worldnet` gets its own message too, and for a different
    # reason than assets: the module IS real and frozen on every target,
    # so "this MicroPython does not have" was a lie — and the design is
    # that an app never imports it (ui.py says so in as many words). The
    # whole Tulip World protocol an app wants is wrapped on the screen,
    # so a leaderboard request that reaches for the raw client should be
    # redirected to the API, not told the module is missing. Reported
    # from a Tulip exactly that way: "use the leaderboard API" died on
    # this message with nowhere to go.
    if "worldnet" in imported(code) and "worldnet" not in (also or set()):
        return False, ("it does `import worldnet`, which an app never "
                       "uses directly. Tulip World is already on the "
                       "screen: `self.ui.kv_set(\"high_scores\", value, "
                       "done=cb)` and `self.ui.kv_get(key, done=cb)` are "
                       "this app's own key-value shelf (value is anything "
                       "JSON carries; done gets err=None on success), "
                       "`ui.world_user()` says who is signed in, and "
                       "`ui.world_login()` sends them somewhere to sign "
                       "in. No import needed")
    unknown = sorted(imported(code) - KNOWN - (also or set()))
    if unknown:
        return False, ("it imports %s, which this MicroPython does not have"
                       % ", ".join(unknown))
    why = bad_c(code)
    if why:
        return False, why
    return True, ""


# ------------------------------------------------------------- the model

TOOLS = reference.TOOLS + [assets.TOOL]

# Words that mean "I want pictures". If one of these is in the request
# and the answer comes back with no art at all, that is a miss worth one
# more round — somebody who writes "use the art for this" and gets
# rectangles has been ignored, not interpreted.
ART_WORDS = ("art", "sprite", "sprites", "asset", "assets", "picture",
             "pictures", "image", "images", "graphic", "graphics",
             "artwork", "kenney", "tileset", "icon", "icons")


def wants_art(text: str) -> bool:
    words = re.split(r"[^a-z]+", (text or "").lower())
    return any(w in ART_WORDS for w in words)


def draws_pictures(code: str, have: tuple = ()) -> bool:
    """Does this code put a PICTURE on screen without an assets block?

    The question `wants_art` is really asking is "did any pictures come
    back", and an empty manifest is only a PROXY for it — a bad one,
    because there are two perfectly good ways to draw a picture that
    order nothing:

    - `appicon`, which draws the icon of an app already on the machine.
    - `art.node("ship.png")` for a picture the folder ALREADY holds,
      which is `have` and is exactly what an update should do.

    It cost a real generation. `bouncy` was asked for "actual tulip
    icons... don't use external icons"; the answer used `appicon` and
    was CORRECT, and because it ordered no art the forced round told it
    "you drew shapes instead" and sent it off to search Kenney — so the
    one thing the request forbade is what got written. `icon` is in
    ART_WORDS, so the request tripped it three times over.
    """
    if "appicon" in imported(code):
        return True
    return any(n and n in code for n in have)


def echoable(content):
    """An assistant turn, minus the blocks the API will not take back.

    A model may emit an EMPTY text block before a tool_use — a
    zero-length thought — and the API accepts that going out and rejects
    it coming back in: `messages: text content blocks must be
    non-empty`, HTTP 400, which surfaces as "could not write that one"
    and looks exactly like a model failure. It is not: it is this loop
    handing back what it was given.

    Two of three generations died on it, and INTERMITTENTLY, because
    whether the block appears at all is up to the model. Filtering here
    rather than at each of the three append sites, so a fourth cannot
    forget.
    """
    out = []
    for b in content:
        if getattr(b, "type", "") == "text" and not (
                getattr(b, "text", "") or "").strip():
            continue
        out.append(b)
    if not out:
        # ...and it must never come back EMPTY, which is the other way
        # the same rule bites: an assistant turn with no content at all
        # is rejected exactly like one with an empty block in it. A
        # model whose whole turn was a zero-length thought is rare and
        # real, and a placeholder is cheaper than the 400.
        return [{"type": "text", "text": "(thinking)"}]
    return out


def _roll_cache(messages: list[dict]) -> None:
    """One rolling cache breakpoint on the newest message.

    The static system+tools prefix has its own; this one keeps the
    loop's growing history (big re-sent tool results — a whole app can
    be 40 KB) read from cache instead of re-sent at full price. Two
    breakpoints total, well under the limit of four.
    """
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            for b in c:
                if isinstance(b, dict):
                    b.pop("cache_control", None)
    if messages:
        c = messages[-1].get("content")
        if isinstance(c, list) and c and isinstance(c[-1], dict):
            c[-1]["cache_control"] = {"type": "ephemeral"}


def pitfalls() -> str:
    """The curated list of what generated apps actually get wrong.

    A FILE rather than more lines in prompt.py, because writing a fact
    down should be a one-line edit and a push. Read fresh each time so a
    redeploy is the whole publish step; it is a couple of KB and the
    request costs seconds.
    """
    try:
        text = (HERE / "pitfalls.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    body = text.split("---", 1)[-1].strip()
    if not body:
        return ""
    return ("\n\nWHAT GENERATED APPS ACTUALLY GET WRONG — every one of "
            "these has happened, with the error text it produces. Do not "
            "reproduce them:\n\n" + body + "\n")


def amy_guidance() -> str:
    """The curated AMY sound-design guidance, appended to every request.

    The AMYboard generator in tulipcc proved the shape: it has the same
    three reference tools and the same vendored amy docs as this server,
    and it still needed a maintainer-edited AMY_AGENTS.md in the system
    prompt — because a model does not look up what it does not know it
    is wrong about. It "knows" a plausible AMY (GM program numbers for
    patches, a drum kit on an allocated synth) and writes it
    confidently; only an always-on correction catches that class. Both
    of those examples are from THIS server's generation log.

    pitfalls()'s loading rules: a file so an edit is a push, read fresh
    each request, stable bytes so the prompt cache stays warm. Costs
    ~3k tokens, which prompt caching prices at a fraction of a cent on
    warm requests — noise against the tool loop it often saves.
    """
    try:
        text = (HERE / "amy_guidance.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    body = text.split("---", 1)[-1].strip()
    if not body:
        return ""
    return ("\n\nMAKING SOUND — authoritative AMY guidance; prefer these "
            "patterns over what you already believe:\n\n" + body + "\n")


def c_guidance() -> str:
    """C inside an app, and the one kind of app friend turns down.
    amy_guidance()'s loading rules and reasons."""
    try:
        text = (HERE / "c_guidance.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    body = text.split("\n---\n", 1)[-1].strip()
    if not body:
        return ""
    return "\n\nC, AND EXCLUSIVE APPS:\n\n" + body + "\n"


def declined(raw: str) -> str:
    """The sentence of a `CANNOT:` answer, or "" for any other.

    Only when it is the WHOLE answer: one with a code block in it is an
    app, whatever else it says, and judged as one."""
    m = re.match(r"\s*\**CANNOT:\**\s*(.+)", raw or "", re.S)
    if not m or "```" in raw:
        return ""
    said = " ".join(m.group(1).split())
    for fancy, plain in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'),
                         ("\u201d", '"'), ("\u2014", "-"), ("\u2013", "-")):
        said = said.replace(fancy, plain)
    # drawn on a Tulip, whose faces are Latin-1
    said = said.encode("latin-1", "ignore").decode("latin-1")
    return said if len(said) <= 400 else said[:397] + "..."


# The last few failures reported by real machines, newest last. In
# MEMORY on purpose: this is evidence to read while deciding what to
# write into pitfalls.md, not a record to keep. Railway's own log has
# the durable copy (every one is printed), and a database for a list
# somebody reads once a week would be a dependency bought with nothing.
LESSONS: list[dict] = []
LESSONS_MAX = 60


def generate(request_text: str, app_name: str,
             files: dict[str, str] | None,
             rid: str = "") -> dict[str, Any]:
    import anthropic       # lazy: the module imports without the dep

    client = anthropic.Anthropic(api_key=API_KEY)
    system_text = (prompt_mod.SYSTEM + pitfalls() + amy_guidance()
                   + c_guidance()
                   + reference.TOOL_GUIDANCE + assets.GUIDANCE)
    system = [{"type": "text", "text": system_text,
               "cache_control": {"type": "ephemeral"}}]
    # CHANGE A LONG FILE, DO NOT REPRINT IT. The decision is made from
    # the file itself rather than from the request, because the request
    # does not know how big the app is — "add a paddle" is a small edit
    # to a 400-line app and a whole file to a new one.
    base = (files or {}).get("main.py") or ""
    want_edits = base.count("\n") + 1 >= EDIT_MIN_LINES
    # KEPT, because the dashboard needs to show what went IN. This is
    # the whole user turn as the model receives it — the request, the
    # code being changed, and the folder's art listing with each id
    # described — and it is the context that decides whether an answer
    # was any good. The system prompt and the tool definitions are not
    # here on purpose: they are the same on every row and would be most
    # of the database.
    framed = prompt_mod.frame_request(request_text, app_name, files,
                                      edits=want_edits)
    messages: list[dict[str, Any]] = [{"role": "user", "content": framed}]

    totals = {"in": 0, "out": 0, "cache": 0}

    def call(use_tools: bool):
        # CHECKED HERE because this is the one place every model call goes
        # through -- the first answer, each tool turn, and the missing-art
        # retry. Anywhere else and one of those loops would keep spending.
        if _stopped(rid):
            raise _Stopped()
        _roll_cache(messages)
        kw: dict[str, Any] = dict(model=MODEL, max_tokens=MAX_TOKENS,
                                  system=system, messages=messages)
        # THE TOOLS ARE ALWAYS SENT, and switched off rather than left
        # out. They are part of what the model's thinking blocks are tied
        # to, so a call without them is a 400 on Sonnet 5.5 and later once
        # it has thought; and they come first in the cached prefix, so
        # leaving them out also paid for the whole system prompt again.
        kw["tools"] = TOOLS
        if not use_tools:
            kw["tool_choice"] = {"type": "none"}
        if EFFORT:
            kw["output_config"] = {"effort": EFFORT}
        r = client.messages.create(**kw)
        u = getattr(r, "usage", None)
        totals["in"] += getattr(u, "input_tokens", 0) or 0
        totals["out"] += getattr(u, "output_tokens", 0) or 0
        totals["cache"] += getattr(u, "cache_read_input_tokens", 0) or 0
        return r

    resp = call(True)
    turns = tool_calls = 0
    used_reference = False
    while getattr(resp, "stop_reason", "") == "tool_use":
        messages.append({"role": "assistant",
                         "content": echoable(resp.content)})
        results: list[dict[str, Any]] = []
        used_reference = False
        for block in resp.content:
            if getattr(block, "type", "") != "tool_use":
                continue
            tool_calls += 1
            if block.name == "search_assets":
                out = assets.run_tool(block.input)
            else:
                used_reference = True
                out = reference.run_tool(block.name, block.input)
            tr: dict[str, Any] = {"type": "tool_result",
                                  "tool_use_id": block.id,
                                  "content": out.get("content", "")}
            if out.get("is_error"):
                tr["is_error"] = True
            results.append(tr)
        # ONLY READING COSTS A TURN. The cap exists to stop a model
        # spending a minute in the corpus, and searching art is neither
        # slow nor the thing being rationed — it is the thing we want
        # more of. A complex app that reads two files and then has no
        # budget left to look for a sprite is exactly how "use the art"
        # ends up as rectangles.
        if used_reference:
            turns += 1
        capped = turns >= MAX_TOOL_TURNS
        if capped:
            results.append({"type": "text",
                            "text": "That is enough looking things up. "
                                    "Write the app now."})
        messages.append({"role": "user", "content": results})
        resp = call(not capped)
        if capped:
            break

    # What the app already imported is allowed to stay imported — and so
    # is anything its own folder supplies: a companion module the client
    # sent is importable by name wherever the app runs.
    had = folder_modules(files)
    for text in (files or {}).values():
        had |= imported(text or "")

    raw = "".join(b.text for b in resp.content
                  if getattr(b, "type", "") == "text")
    stop = getattr(resp, "stop_reason", "")

    # NO TEXT AT ALL is a different failure from bad text, and it needs a
    # different answer. The tool loop can end with a turn that says
    # nothing — measured: `stop=end_turn, raw=0 chars` — and asking that
    # conversation to "correct" itself is asking about an answer that
    # was never given. Start again from a CLEAN pair of messages with no
    # tools: the reading is already done and in the history we are
    # throwing away, but the request is small and the model has the
    # whole system prompt.
    if not raw.strip():
        print("[friend] empty answer (stop=%s) — asking again, plainly"
              % stop, flush=True)
        # NO PREFILL. Seeding the assistant turn with "```python" is the
        # cheapest way to make "say nothing" unavailable as a next
        # token, and this model refuses it outright: "does not support
        # assistant message prefill. The conversation must end with a
        # user message." So the same pressure goes in the user turn
        # instead, where it is a request rather than a suffix.
        #
        # AND IT ASKS FOR WHAT THE FIRST CALL ASKED FOR. This used to
        # drop `edits=` on the floor, so the re-ask told the model to
        # reprint the WHOLE file — for an app long enough to be on the
        # edit protocol in the first place, which is to say every app
        # where a reprint is most likely to run out of room. That is the
        # call that produced the one truncation this was all found from:
        # an 873-line app, asked for whole, came back at 628.
        messages = [{"role": "user",
                     "content": prompt_mod.frame_request(
                         request_text, app_name, files, edits=want_edits)
                     + ("\n\nMake the change now, as SEARCH/REPLACE edit "
                        "blocks. Do not use any tools and do not explain."
                        if want_edits else
                        "\n\nWrite the file now, in one ```python block. "
                        "Do not use any tools and do not explain.")}]
        resp = call(False)
        raw = "".join(b.text for b in resp.content
                      if getattr(b, "type", "") == "text")
        stop = getattr(resp, "stop_reason", "")

    # TURNED DOWN, and that is an answer: no retry, no art round. An
    # exclusive app is built on a computer, and asking the model again
    # would only talk it into writing something else and calling it one.
    cannot = declined(raw)
    if cannot:
        print("[friend] %s declined: %s" % (app_name, cannot), flush=True)
        return {"ok": False, "why": cannot, "declined": True, "files": {},
                "sent": framed, "binaries": {}, "note": "", "assets": [],
                "problems": [], "tool_calls": tool_calls, "raw_code": "",
                "answer": raw, "stop": stop, "edits": "", "tokens": totals}

    code, manifest, note, edit_why = resolve_answer(raw, base, want_edits)
    # WHAT THE MODEL ACTUALLY SENT, kept for the dashboard. `code` is
    # the RESULT; reading a 216-line file to find the two lines that
    # moved is doing the diff by eye. Empty when the answer was a
    # whole file, which is exactly what parse_edits returns for one.
    applied = parse_edits(raw) if (want_edits and not edit_why) else []
    ok, why = validate(code, had)
    if edit_why:
        # An edit that would not apply is not "no code in the answer" —
        # say which block, so the retry below can be specific.
        ok, why = False, edit_why
    # RAN OUT OF ROOM IS A FAILURE BY ITSELF, and it used to be only a
    # nicer wording on a failure something else had already found. That
    # is backwards: `stop_reason == "max_tokens"` is the one fact that
    # says an answer is INCOMPLETE, and nothing downstream can rederive
    # it — a file cut off partway through a class body compiles, and a
    # truncated edit list applies the edits that arrived. So it is
    # consulted BEFORE the answer is judged rather than after.
    #
    # NOTE this is NOT what produced the short file that prompted all of
    # this: that one measured ~7,060 tokens against a 16,000 ceiling, so
    # it was a model that stopped reprinting rather than one that ran out
    # of room. The check is here because it is a hole regardless, and
    # because it was a hole this cheap to close; the `.present()` check
    # in validate() is what actually catches an abandoned reprint.
    if stop == "max_tokens":
        why = ("the answer was cut off before the end — it ran out of "
               "room%s. The app may be too big to rewrite in one go"
               % ("" if ok else ": %s" % why))
        ok = False
    if not ok:
        # The two facts that tell a truncation from a model that wandered
        # off, and neither is visible from the 422 the caller gets.
        print("[friend] first pass not ok: %s (stop=%s, raw=%d chars, "
              "tail=%r)" % (why, stop, len(raw), raw[-120:]), flush=True)

    # ONE corrective retry, and it names the fault. A model that is told
    # "invalid" writes the same thing again; one told "it sits in `while
    # surfer.tick()`, the host owns the loop" fixes it. Cheaper than
    # failing a person who is standing at a machine.
    if not ok:
        messages.append({"role": "assistant",
                         "content": echoable(resp.content)})
        # THE WHOLE FILE IS THE FALLBACK, and this is the one failure
        # mode the edit protocol adds: a SEARCH block that does not match
        # the file exactly. It costs one extra call in the bad case and
        # saves most of an answer in the common one — and asking for
        # edits again would most likely reproduce the same near-miss.
        # ...EXCEPT WHEN WHAT FAILED WAS THE LENGTH. "Output the complete
        # file" is the one instruction guaranteed to fail again the same
        # way, so a retry after a truncation asks for EDITS instead —
        # which is the whole reason the edit protocol exists, and is a
        # few hundred tokens where the reprint was ten thousand.
        if stop == "max_tokens" and base:
            ask = ("That answer was cut off before the end — it was too "
                   "long to finish. Do NOT reprint the file. Make the "
                   "change as SEARCH/REPLACE edit blocks instead, "
                   "touching only the lines that move.")
        elif edit_why:
            # THE WHOLE FILE IS THE FALLBACK, and this is the one failure
            # mode the edit protocol adds: a SEARCH block that does not
            # match the file exactly. It costs one extra call in the bad
            # case and saves most of an answer in the common one — and
            # asking for edits again would most likely reproduce the same
            # near-miss.
            ask = ("Those edits could not be applied: %s\n"
                   "Do not try to edit again. Output the COMPLETE "
                   "file in one ```python block, with your change "
                   "made, and nothing else." % edit_why)
        else:
            ask = ("That will not run: %s. Output the corrected file "
                   "and nothing else." % why)
        messages.append({"role": "user", "content": ask})
        want_edits2 = stop == "max_tokens" and bool(base)
        resp = call(False)
        raw = "".join(b.text for b in resp.content
                      if getattr(b, "type", "") == "text")
        if want_edits2:
            code2, manifest2, note2, edit_why2 = resolve_answer(
                raw, base, True)
            if code2 and not edit_why2:
                applied = parse_edits(raw)
        else:
            code2, manifest2, note2 = split_answer(raw)
        if code2:
            if not want_edits2:
                applied = []  # the retry sent a whole file after all
            code, note = code2, (note2 or note)
            manifest = manifest2 or manifest
        ok, why = validate(code, had)
        stop = getattr(resp, "stop_reason", "")
        # The retry can run out of room too, and a second silent
        # truncation is worse than the first: this one would be written.
        if stop == "max_tokens":
            ok, why = False, ("the answer was cut off before the end, "
                              "twice. This app is too big to change in "
                              "one go — ask for a smaller change")
        if not ok:
            print("[friend] retry not ok either: %s (stop=%s, raw=%d)"
                  % (why, getattr(resp, "stop_reason", ""), len(raw)),
                  flush=True)

    # WHAT THE FOLDER ALREADY HOLDS, and this read the wrong half of the
    # message for as long as it has existed. The client does not send a
    # file per picture — it sends ONE entry, `assets`, whose VALUE is the
    # names one per line (read_app in friend.py; the bytes are
    # deliberately not sent). Iterating `files` yields its KEYS —
    # `main.py`, `assets` — and neither ends in `.png`, so `have` was
    # ALWAYS EMPTY and every picture an app already had looked invented.
    #
    # The cost was not a wrong note, it was three wasted turns: on every
    # update `_art` called the existing art missing, and the retry told
    # the model "these do not exist, the app cannot start" — so it went
    # off to search and re-declare the art instead of doing the thing
    # that was actually asked for. Reported as "I've tried 3 turns to get
    # it to scale sprites", with `[friend] art missing for
    # explosion1.png - asking again` in the log for each of them.
    #
    # prompt.py reads the same field CORRECTLY ("this app's folder
    # already has these pictures"), so the two halves of one fact
    # disagreed inside a single request.
    #
    # IT IS COMPUTED HERE, above the art round, because that round needs
    # it too: an answer redrawing a picture the folder already has HAS
    # come back with art, and the round exists for answers that have
    # not. It is a fact about the REQUEST, not about any answer, so
    # nothing below can move it.
    have = tuple(n.strip() for n in
                 (files or {}).get("assets", "").splitlines() if n.strip())
    # ...and any key that IS a picture, so a client that sends them that
    # way instead is not a silent regression.
    have += tuple(n for n in (files or ()) if n.endswith(".png"))

    # ART WAS ASKED FOR AND NONE CAME BACK. One more round, with the
    # tools still on, saying so plainly — the same shape as the
    # corrective retry above and for the same reason: a model told
    # "wrong" repeats itself, and a model told WHAT was wrong fixes it.
    #
    # ...EXCEPT THAT "NO ASSETS BLOCK" IS NOT "NO ART", and believing it
    # was cost a correct answer. See `draws_pictures`: an answer drawing
    # the machine's own app icons, or a picture this folder already
    # holds, ordered nothing and is exactly right.
    if (ok and not manifest.strip() and wants_art(request_text)
            and not draws_pictures(code, have)):
        print("[friend] art was asked for and none came back - asking again",
              flush=True)
        messages.append({"role": "assistant",
                         "content": echoable(resp.content)})
        # AN OFFER, NOT AN ORDER, and the difference is a whole
        # generation. This used to assert "you drew shapes instead" —
        # a thing this code cannot actually know, and which was FALSE
        # for the answer that prompted the rewrite: `bouncy` was told
        # "actual tulip icons... don't use external icons", answered
        # correctly with `appicon`, and was ordered off to Kenney by a
        # sentence that left it no way to say no. `draws_pictures`
        # above now catches that case before the round fires; this
        # names the escape hatch anyway, because the next way to draw a
        # picture without ordering one is not one either of us has
        # thought of yet.
        #
        # Saying no is free: the acceptance test below takes the new
        # answer only when it carries a manifest, so repeating the file
        # unchanged leaves the original standing.
        messages.append({"role": "user", "content":
                         "The request mentioned pictures and this answer "
                         "has no ```assets block. If that was deliberate "
                         "— you drew the machine's own pictures with "
                         "`appicon`, or files this folder already has, or "
                         "the request asked you NOT to use library art — "
                         "then it is right: say so in one line and output "
                         "the file again unchanged, with no assets block. "
                         "Otherwise you drew shapes where art was wanted: "
                         "call search_assets, pick real paths, and output "
                         "the file again with an ```assets block. If a "
                         "search genuinely returns nothing for something, "
                         "use art for the parts it does find."})
        resp = call(True)
        while getattr(resp, "stop_reason", "") == "tool_use":
            messages.append({"role": "assistant",
                             "content": echoable(resp.content)})
            more: list[dict[str, Any]] = []
            for block in resp.content:
                if getattr(block, "type", "") != "tool_use":
                    continue
                tool_calls += 1
                o = (assets.run_tool(block.input)
                     if block.name == "search_assets"
                     else reference.run_tool(block.name, block.input))
                tr2: dict[str, Any] = {"type": "tool_result",
                                       "tool_use_id": block.id,
                                       "content": o.get("content", "")}
                if o.get("is_error"):
                    tr2["is_error"] = True
                more.append(tr2)
            messages.append({"role": "user", "content": more})
            resp = call(True)
        raw2 = "".join(b.text for b in resp.content
                       if getattr(b, "type", "") == "text")
        code2, manifest2, note2 = split_answer(raw2)
        ok2, _why2 = validate(code2, had)
        if ok2 and manifest2.strip():
            code, manifest, note = code2, manifest2, (note2 or note)

    # A NAME THE CODE USES AND THE MANIFEST LOST IS A CRASH, not a
    # cosmetic problem: `assets.PLAYER` on a module that never got a
    # PLAYER is an AttributeError on the first frame. This used to be
    # reported as a "...but:" underneath "wrote main.py - say /run to
    # try it", which is the machine telling somebody to run something it
    # has just worked out cannot start. So it gets the same treatment
    # every other fault here gets: name it, ask again, and refuse if the
    # second answer is no better.
    # `have` — what the folder already holds — is computed above the art
    # round, which needs it too; see the note there for what it is and
    # for the three-wasted-turn bug that came of reading it wrongly.
    art = _art(code, manifest, have, listed=files is not None)
    if art["missing"]:
        print("[friend] art missing for %s - asking again"
              % ", ".join(sorted(art["missing"])), flush=True)
        messages.append({"role": "assistant",
                         "content": echoable(resp.content)})
        # LED BY THE REASON, not by a guess at it. This said "These do
        # not exist", which is one of the two things that can be wrong
        # and was the wrong one for the failure that prompted this: the
        # art existed perfectly well and the NAME was illegal, so the
        # model was told to go and search for a picture it had already
        # found. Both causes read correctly off why_missing.
        messages.append({"role": "user", "content":
                         "The app cannot start, because the code draws "
                         "pictures it will not have: %s\n"
                         "If the NAME was refused, the left-hand side of an "
                         "assets line is a file name — lower case letters, "
                         "digits and _, ending .png — and the code must "
                         "open that same name. If the PATH does not exist, "
                         "call search_assets to find what does. Then output "
                         "the whole file again with a corrected ```assets "
                         "block. If nothing suitable exists for one of "
                         "them, draw THAT one with shapes and take its name "
                         "out of the assets block."
                         % "; ".join(art["why_missing"])})
        resp = call(True)
        while getattr(resp, "stop_reason", "") == "tool_use":
            messages.append({"role": "assistant",
                             "content": echoable(resp.content)})
            more2: list[dict[str, Any]] = []
            for block in resp.content:
                if getattr(block, "type", "") != "tool_use":
                    continue
                tool_calls += 1
                o = (assets.run_tool(block.input)
                     if block.name == "search_assets"
                     else reference.run_tool(block.name, block.input))
                tr3: dict[str, Any] = {"type": "tool_result",
                                       "tool_use_id": block.id,
                                       "content": o.get("content", "")}
                if o.get("is_error"):
                    tr3["is_error"] = True
                more2.append(tr3)
            messages.append({"role": "user", "content": more2})
            resp = call(True)
        raw3 = "".join(b.text for b in resp.content
                       if getattr(b, "type", "") == "text")
        code3, manifest3, note3 = split_answer(raw3)
        ok3, _why3 = validate(code3, had)
        if ok3 and code3:
            art3 = _art(code3, manifest3, have,
                        listed=files is not None)
            if not art3["missing"]:
                code, manifest, note = code3, manifest3, (note3 or note)
                art = art3

    if ok and art["missing"]:
        # Nothing is written. An app that cannot start is not a smaller
        # win than no app; it is a crash with a filename on it.
        ok = False
        # AND THE SAME HERE, because this sentence is the one a PERSON
        # reads. "the art it asked for is not in the Kenney library"
        # asserts a cause the reason may flatly contradict — reported
        # from a Tulip as that line under a complaint about a NAME, for
        # a picture the person had picked out of atlas themselves and
        # could see was there. Say what is wrong; do not diagnose it.
        # rstrip the join: a reason that ends in its own full stop
        # otherwise reads "...the id it gets.. Ask again", and a person
        # squinting at a garbled-looking error trusts it less.
        why = ("the code draws art it will not have: %s. Ask again and say "
               "what to draw with shapes instead"
               % "; ".join(art["why_missing"]).rstrip("."))

    out_files: dict[str, str] = {}
    pngs: dict[str, bytes] = {}
    used: list[dict] = []
    problems: list[str] = art["problems"]
    if ok:
        pngs = art["pngs"]
        used = art["used"]
        if code:
            out_files["main.py"] = code + "\n"
    # SAY HOW THE ANSWER ENDED, on the way OUT and not only when
    # something went wrong. The log used to print a stop_reason only on
    # the failing paths, so the one case worth catching — an answer that
    # ran out of room and was accepted anyway — was the one case that
    # left no trace at all, and reconstructing it meant reading the
    # written file for a missing last line. One line per generation.
    print("[friend] %s %s: stop=%s, %d lines out (%d in)"
          % (app_name, "ok" if ok else "REFUSED", stop,
             (code or "").count("\n") + 1 if code else 0,
             base.count("\n") + 1 if base else 0), flush=True)

    # THE PICTURES RIDE IN THEIR OWN FIELD, base64'd. `files` is text and
    # has to stay text -- the client writes it with `open(p, "w")` and a
    # PNG through that is a corrupted PNG on some targets and a
    # UnicodeDecodeError on the rest. Two fields also means an older
    # client simply gets no art rather than a folder full of mojibake.
    return {"ok": ok, "why": why, "files": out_files,
            "sent": framed,
            "binaries": {n: base64.b64encode(b).decode()
                         for n, b in pngs.items()},
            "note": note,
            "assets": used, "problems": problems, "tool_calls": tool_calls,
            # What was COMPILED, kept for the log even when it never
            # became a file — see the store call in do_generate. Not sent
            # to the client: an app that failed to parse is not something
            # to write into somebody's folder.
            "raw_code": code,
            # THE ANSWER ITSELF, and how it ended. Everything else here is
            # DERIVED from it, and when a generation comes back short the
            # derivation is exactly what you cannot reason backwards
            # through: a 628-line file out of an 873-line app looks the
            # same whether the answer was cut off mid-fence or the model
            # closed the fence and stopped. `stop` separates them in one
            # word and neither was kept.
            "answer": raw,
            "stop": stop,
            "edits": edits_text(applied),
            "tokens": totals}


def _blank(lines: list[str], start: tuple, end: tuple) -> None:
    """Space out the span `start`..`end` of `lines`, newlines kept.

    Blanking rather than deleting, so every row and column after it is
    where it was: `_art` reports names and the caller quotes them, and a
    line number that has quietly moved is worse than no line number.
    """
    (r1, c1), (r2, c2) = start, end
    for r in range(r1, r2 + 1):
        line = lines[r - 1]
        a = c1 if r == r1 else 0
        b = c2 if r == r2 else len(line)
        lines[r - 1] = line[:a] + "".join(
            "\n" if ch == "\n" else " " for ch in line[a:b]) + line[b:]


def _code_only(src: str) -> str:
    """`src` with # comments and docstrings spaced out.

    **A COMMENTED-OUT LINE IS NOT SOMETHING THE APP DRAWS**, and this
    function exists because a dead one refused two whole generations of
    somebody's app. `face_ball` carried

        #slime.set_image(art.image("slime_dead.png"))

    left behind from debugging, against a folder holding
    `slime_pink_dead.png` and `slime_green_dead.png` and no such file as
    `slime_dead.png` — because there never was one. `_art` read the file
    as text, so the dead line counted as art the app opens, `ok` went
    False and NOTHING WAS WRITTEN: two requests about a splash-screen
    button, refused with a lecture about how art files are named. It
    came right by accident, when the corrective round talked the model
    into deleting the comment.

    A docstring is the same trap with a wider mouth — a file whose notes
    at the top mention a picture it used to use would refuse itself for
    ever, and this app's notes are exactly that shape.

    `ui._code_only` is the same predicate on the machine, where `is_app`
    needs it for `synth.py`'s docstring showing `class Parallax(ui.App)`
    in an example. It is not shared: that one is MicroPython's, splits on
    quote runs by parity, and says so — this side is CPython with a
    tokenizer in the stdlib, and the failure directions are opposite.
    There a mis-strip declines to launch something; here it refuses to
    write somebody's app.

    ONLY COMMENTS AND DOCSTRINGS COME OUT. Every other string stays,
    because a name in a string is precisely what the caller is looking
    for — `art.node("ship.png")` is the shape of the whole question.

    A file that will not TOKENIZE will not compile either, so `validate`
    has already refused it for the reason that matters; "" is then the
    honest answer, and it says nothing about the art rather than sending
    the model to fix names in a file whose real fault is a syntax error.
    """
    text = src if src.endswith("\n") else src + "\n"
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError, ValueError):
        return ""
    lines = text.splitlines(True)
    drop = []
    # THE FIRST TOKEN OF A LOGICAL LINE is what makes a string a
    # docstring, so `fresh` tracks that and nothing else: a bare string
    # standing alone as a statement is documentation wherever it appears,
    # which is more than Python's own rule (module, class and function
    # heads) and is the right reading here — nothing DRAWS a string it
    # throws away.
    fresh = True
    for i, tok in enumerate(toks):
        if tok.type == tokenize.COMMENT:
            drop.append(tok)
            continue
        if tok.type in (tokenize.NEWLINE, tokenize.NL):
            fresh = True
            continue
        if tok.type in (tokenize.INDENT, tokenize.DEDENT,
                        tokenize.ENCODING):
            continue
        if tok.type == tokenize.STRING and fresh:
            nxt = next((t for t in toks[i + 1:]
                        if t.type != tokenize.COMMENT), None)
            if nxt is not None and nxt.type in (tokenize.NEWLINE,
                                                tokenize.NL,
                                                tokenize.ENDMARKER):
                drop.append(tok)
        fresh = False
    for tok in drop:
        _blank(lines, tok.start, tok.end)
    return "".join(lines)


def _art(code: str, manifest: str, have: tuple = (),
         listed: bool = True) -> dict:
    """Bake a manifest, and say which pictures the CODE will miss.

    `have` is what the app folder ALREADY holds, sent up by the client:
    on an update the code may quite correctly open a picture no line of
    this round's manifest mentions, because last round wrote it.

    Split out because it runs twice -- once on the first answer and once
    on the corrected one -- and because "which names did not survive" is
    the question the caller acts on, not a string it prints.

    **HALF OF THIS USED TO BE ABOUT assets.py BEING REPLACED**, and that
    half is gone with it. The art is FILES in the app folder now, so an
    update that forgets to re-declare `ship.png` leaves `ship.png`
    exactly where it was; there is no way for a short manifest to delete
    a picture the code still draws. What is left is the honest question:
    did the model ask for art that does not exist, and does the code
    need it?
    """
    out: dict[str, Any] = {"pngs": {}, "used": [], "problems": [],
                           "missing": set(), "why_missing": []}
    # WHAT THE APP ACTUALLY DRAWS, which is not the same as what is in
    # the file: both scans below read this and never `code`. See
    # `_code_only` for the commented-out line that refused an app twice.
    body = _code_only(code)
    # NO EARLY RETURN ON AN EMPTY MANIFEST. It used to bail here, which
    # skipped the "does the code open a picture nothing has?" check
    # below — and an answer with NO assets block whose code nonetheless
    # draws `ship.png` is precisely the commonest way to get that wrong.
    # `parse_manifest("")` is an empty list and every loop below is a
    # no-op, so there is nothing to guard against.
    wants, bad = assets.parse_manifest(manifest)
    out["problems"] += bad
    # WHAT THE MANIFEST ASKED FOR, INCLUDING THE LINES THAT WERE WRONG —
    # and the `.png` test that used to be here is exactly how a broken
    # app shipped. A line reading `BG_TILE = <path> @ 64` has a head
    # that does not end in `.png`, so it was not "asked" for by anything
    # and the check below had nothing to compare the code against: the
    # bad name became a NOTE under "wrote main.py" and the app crashed
    # on its first frame with `no BG_TILE.png in this app's folder`.
    #
    # A head is whatever is left of the `=`. Whether it is a legal file
    # name is `parse_manifest`'s question and it has already answered it;
    # this one only has to know that the model meant to have a picture.
    asked = set()
    for line in manifest.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # THERE IS NO LEFT-HAND SIDE ANY MORE. A line names a SPRITE and
        # the file is that sprite's id, so what a failed line intended is
        # derivable only when it named an id — which is the spelling the
        # prompt asks for and the one atlas prints. This used to read
        # `line.split("=")[0]`, the filename the model picked, and there
        # is no longer one to pick.
        if "=" in line:
            _lhs, _, line = line.partition("=")
            line = line.strip()
        ref = line.split("@")[0].strip().strip("\"'")
        if assets.assetid.looks_like_id(ref):
            asked.add("%s.png" % assets.assetid.normalise(ref))
        elif ref.lower().endswith(".glb"):
            # A MODEL LINE'S INTENT IS ITS STEM: the file the folder
            # gets is the model's own basename, so a line that failed
            # (no such model) still says which name the code will open.
            asked.add(ref.rsplit("/", 1)[-1])
    got = {n for n, _p, _s in wants}
    for name in sorted(asked - got):
        # ONLY IF THE CODE USES IT. A manifest line for a picture the app
        # never draws is litter, not a crash -- and neither is one only a
        # comment mentions, which is why this reads `body`.
        if name in body:
            out["missing"].add(name)
            # THE REASON, and it has to be found by SEARCHING rather than
            # by prefix: parse_manifest writes a name-shaped complaint as
            # `'BG_TILE' is not a file name ...`, quoted and not
            # colon-terminated, so a startswith test fell through to the
            # bare name and the model was told which picture was missing
            # without being told what was wrong with it.
            out["why_missing"].append(
                next((b for b in bad if name in b), name))

    # ...AND THE SAME QUESTION THE OTHER WAY ROUND: a picture the CODE
    # opens that no manifest line ever baked. On a first round that is a
    # name the model invented; on an UPDATE it may well be a file the
    # folder already has from last time, which is why this is only a
    # complaint when the client did not send that name back to us.
    #
    # `art.node("ship.png")` and `art.image("ship.png")` are the two
    # spellings there are, so one pattern finds both — matched on the
    # STRING rather than on the call, because a name built at runtime is
    # not something a regex can chase and a false alarm here refuses a
    # perfectly good app.
    #
    # **IT MATCHES ANY NAME, NOT A LEGAL ONE**, and that distinction is
    # the whole point of the check. The pattern was
    # `[a-z][a-z0-9_]*\.png`, i.e. exactly the names `_NAME` accepts —
    # so a code line reading `art.node("BG_TILE.png", ...)` matched
    # nothing at all and sailed through the one guard whose job is to
    # catch a picture the app cannot open. The names worth catching here
    # are precisely the ones that are NOT well formed.
    #
    # ...AND ONLY WHEN WE ACTUALLY KNOW WHAT IS IN THE FOLDER. `have` is
    # the CLIENT's listing, so an empty one means either "the folder is
    # empty" or "nobody told me", and this check cannot tell them apart —
    # it just assumed the first and refused the app.
    #
    # That is not hypothetical: a client from before the folder listing
    # was sent for an app with no `main.py` yet sends nothing, so
    # somebody who dropped six pictures into an empty folder and asked
    # for something using them got all six reported as art the app "will
    # not have" — about files sitting right there on their disk. A
    # server that refuses a correct app because it was not told
    # something is worse than one that lets a wrong name through, which
    # the smoke check catches by RUNNING the app a moment later.
    for name in sorted(set(re.findall(r"""["']([A-Za-z0-9_.-]+\.png)["']""",
                                      body))):
        if not listed:
            break
        if name not in got and name not in have:
            out["missing"].add(name)
            # SAY THE RULE, not just the symptom. A name like
            # `flower.png` is not a near miss — it is the OLD convention,
            # where the model chose what to call a picture — and the
            # reply that only says "nothing lists it" sends it off to
            # search for art it may already have rather than to open the
            # file under the name it actually has. An id is five
            # characters from the alphabet in assetid.py; anything else
            # was invented.
            if not assets.assetid.looks_like_id(name[:-4]):
                out["why_missing"].append(
                    "%s: art files are named after the SPRITE — its "
                    "five-character id, like NM4KP.png — and never after "
                    "what you would call it. Either the picture is "
                    "already in the folder under its id (open that name), "
                    "or list the sprite in an assets block and open the "
                    "id it gets." % name)
            else:
                out["why_missing"].append(
                    "%s: the code opens %s but nothing lists it, and the "
                    "app has no such file" % (name, name))
    # ...AND THE SAME SCAN FOR MODELS. `art.mesh("coin.glb")` is the one
    # spelling, and a model the code loads that no assets line lists and
    # the folder has not got is the first frame's OSError. Matched on
    # the STRING, the .png scan's rule — any name, not a legal one.
    for name in sorted(set(re.findall(r"""["']([A-Za-z0-9_.-]+\.glb)["']""",
                                      body))):
        if not listed:
            break
        if name not in got and name not in have:
            out["missing"].add(name)
            out["why_missing"].append(
                "%s: the code loads %s but nothing lists it — put the "
                "model's full path (3d/<kit>/%s) on its own line in the "
                "assets block, no size" % (name, name, name))
    if wants:
        try:
            out["pngs"], out["used"] = assets.bake(wants)
        except Exception as exc:       # noqa: BLE001
            out["problems"].append("art could not be baked: %s" % exc)
    return out


# ------------------------------------------------------------- endpoints

class GenerateRequest(BaseModel):
    request: str
    app: str = "myapp"
    # The client's name for this request, so it can call it off. Empty
    # from an older client, which then simply cannot -- see STOPPED.
    id: str = ""
    files: dict[str, str] | None = None
    # The traceback, when this request is a REPAIR. The client already
    # sends the text inside `request`; naming it separately is what lets
    # the server see that an app it wrote did not run — otherwise every
    # failure this thing causes dies in somebody's session and the
    # corpus never learns anything.
    error: str | None = None


_APP_NAME = re.compile(r"[a-z][a-z0-9_]{0,23}$")


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL, "configured": bool(API_KEY),
            "assets": assets.have_index(), "apps": len(reference.app_names()),
            "store": store.stats()}


@app.get("/api/friend/apps")
def list_apps() -> dict:
    """The apps that ship, for the client's "what do you want to work on".

    The client copies one into a folder of the user's own and edits THAT,
    which is what makes "yeah but I want the ship to be black" a thing
    somebody can say about parallax without breaking parallax.
    """
    return {"apps": reference.app_names()}


@app.get("/api/friend/apps/{name}")
def get_app(name: str) -> dict:
    src = reference.app_source(name)
    if src is None:
        raise HTTPException(status_code=404, detail="No such app")
    return {"app": name, "files": {"main.py": src}}


@app.get("/dashboard")
def dashboard() -> RedirectResponse:
    """THERE IS ONE PANEL NOW, and it is not here.

    friend's dashboard and world's were two pages with two auth stories
    reading two services; they are one page at ADMIN_URL, which holds
    this table unchanged as its FRIEND tab and reaches these routes
    through a proxy on the world service. The redirect stays because
    this link is in bookmarks and in this repo's history.
    """
    return RedirectResponse(adminauth.ADMIN_URL, status_code=307)


@app.get("/dashboard/gen/{rid}")
def dashboard_gen(rid: str) -> RedirectResponse:
    """One generation on its own page — request, context, art, edits or
    a computed diff against the parent, and the result, all of it. The
    dashboard's inline disclosure sat inside a table that reloads
    itself every 20 seconds, so the thing being read kept being
    destroyed under the reader; a page holds still, links, and can say
    what a whole-file rewrite actually changed. The page fetches
    /api/friend/gen/{rid} itself; `rid` is only ever read client-side.
    The page now lives on the panel, which serves it at /admin/gen/{rid}
    behind the one password — this is the old link, forwarded."""
    return RedirectResponse(adminauth.ADMIN_URL.rstrip("/") + "/gen/" + rid,
                            status_code=307)


@app.get("/api/friend/search")
def search(q: str = "", limit: int = 30) -> dict:
    """What has anybody made? — the app store's query, available now.

    PUBLIC and IP-free by construction (store._public never includes
    one), successful apps only, newest first. `/api/friend/gen/{id}`
    hands back the files, which is what a machine that wants to RUN one
    needs.
    """
    return {"apps": store.search(q, limit)}


@app.get("/api/friend/gen/{rid}")
def one(rid: int, request: Request) -> dict:
    d = store.get(rid, admin=_admin(request))
    if d is None:
        raise HTTPException(status_code=404, detail="No such generation")
    return d


@app.get("/api/friend/stats")
def stats() -> dict:
    return store.stats()


@app.get("/api/friend/log")
def log(request: Request, limit: int = 100) -> dict:
    """The operator's view: IPs, failures, timings, token counts."""
    _need_admin(request)
    store.prune()
    return {"log": store.recent(limit, admin=True), "stats": store.stats()}


@app.get("/api/friend/art")
def art(q: str = "", limit: int = 20) -> dict:
    """Search the Kenney index from a client.

    The generator has this as a tool; a PERSON needs it too, because
    "use art" is a wish and "use 2d/Simple Space/ship_A.png" is an
    instruction. Naming the path is the only way to be certain which
    picture you get — the manifest validates against this same index, so
    a path from here always bakes.
    """
    r = assets.search(q, max(1, min(int(limit or 20), 40)))
    return {"query": q, "found": r.get("content", ""),
            "error": bool(r.get("is_error"))}


@app.get("/api/friend/lessons")
def lessons() -> dict:
    """What real machines have reported breaking, newest last.

    The point of the loop: read this, decide which are worth a line, and
    write that line into server/pitfalls.md — where the NEXT generation
    will see it. The machine collects; a person still decides what the
    lesson is, because "this error happened" and "here is the rule that
    prevents it" are not the same sentence.
    """
    return {"lessons": LESSONS, "curated": len(
        [l for l in pitfalls().splitlines() if l.strip().startswith("- ")])}


# ---- calling it off ------------------------------------------------
#
# A generation is twenty to seventy seconds of somebody else's money, and
# the client's only way out used to be to sit there. Esc in friend posts
# the request's id here; generate() checks between model turns and stops
# where it stands.
#
# BETWEEN TURNS is the whole granularity, and it is enough: the expensive
# thing is the NEXT call, not the one in flight. Killing that one would
# mean threads and cancellation tokens for a saving of one turn.
#
# A plain set with a cap, not a store: this is in-memory, per-process and
# forgettable. A stop that arrives after the answer has gone out is a
# no-op, and one that arrives for an id this process never saw is also a
# no-op -- with more than one worker that is what a stop for somebody
# else's request looks like, and doing nothing is the right answer.
STOPPED: set[str] = set()
STOPPED_MAX = 512


class _Stopped(Exception):
    """The client pressed Esc. Not an error — an answer nobody wants."""


def _stopped(rid: str) -> bool:
    return bool(rid) and rid in STOPPED


@app.post("/api/friend/stop")
def do_stop(body: dict) -> dict:
    rid = str((body or {}).get("id") or "")[:64]
    if not rid:
        raise HTTPException(status_code=400, detail="no id")
    STOPPED.add(rid)
    if len(STOPPED) > STOPPED_MAX:          # oldest-ish; a set has no order
        for old in list(STOPPED)[:len(STOPPED) - STOPPED_MAX]:
            STOPPED.discard(old)
    print("[friend] stop %s" % rid, flush=True)
    return {"ok": True}


@app.post("/api/friend/generate")
def do_generate(body: GenerateRequest, request: Request):
    if not API_KEY:
        raise HTTPException(status_code=503,
                            detail="Tulip Friend is not configured here")
    raw = (body.request or "").strip()
    text = " ".join(raw.split()).strip()
    if len(text) < 3:
        raise HTTPException(status_code=400,
                            detail="Say what you want the app to do")
    # THE CAP DEPENDS ON WHO WROTE THE REQUEST. `error` set means this is
    # the machine handing back a traceback, not a person typing — see
    # MAX_REPAIR_CHARS. Checked here rather than at the client, so a
    # Tulip already out in the world is fixed by this deploy alone.
    if len(text) > (MAX_REPAIR_CHARS if body.error else MAX_REQUEST_CHARS):
        raise HTTPException(
            status_code=400,
            detail=("That traceback is too big to send - trim it"
                    if body.error else
                    "That is too long - one or two sentences"))
    name = (body.app or "myapp").strip().lower()
    if not _APP_NAME.match(name):
        raise HTTPException(status_code=400,
                            detail="App names are lower case letters, "
                                   "digits and _")
    files = body.files
    check_files(files)

    if body.error:
        # ONE LINE, greppable, and printed as well as kept: Railway's log
        # is the durable copy and `railway logs | grep 'friend] broke'`
        # is the read path that needs no endpoint at all.
        first = " ".join((body.error or "").split())[:200]
        LESSONS.append({"app": name, "asked": text[:120], "error": first})
        del LESSONS[:-LESSONS_MAX]
        print("[friend] broke: %s" % first, flush=True)

    ip = _client_ip(request)
    # WHO, not just WHERE. friend requires a TULIP WORLD sign-in and the
    # client now sends its token, so the quota follows the ACCOUNT where
    # there is one: a household behind one router is several people, and
    # one person on a phone and then on wifi is one. The IP is the
    # fallback, and it is what every row before this had.
    who = world_name(request.headers.get("x-world-token", ""))
    if REQUIRE_WORLD and not who:
        raise HTTPException(
            status_code=401,
            detail="Sign in to Tulip World first - settings, World tab.")
    mine, everyone = _count(who or ip)
    if everyone >= GLOBAL_PER_DAY:
        raise HTTPException(status_code=429,
                            detail="Tulip Friend is busy - try later")
    if mine >= PER_IP_PER_DAY:
        raise HTTPException(status_code=429,
                            detail="That is %d apps today. Try tomorrow."
                                   % PER_IP_PER_DAY)
    _calls.append((time.time(), who or ip))
    started = time.time()
    # WHAT KIND OF ASK THIS IS, which the app store cares about more than
    # the dashboard: a new app, a change to one, or the machine repairing
    # its own traceback. Chaining an update to its parent is what lets a
    # folder's history be one lineage rather than eight near-identical
    # drafts.
    kind = "repair" if body.error else ("change" if files else "new")
    parent = store.latest_for(name, ip, who) if files else None

    rid = (body.id or "")[:64]
    try:
        # THE MODEL GETS THE NEWLINES BACK ON A REPAIR. Collapsing
        # whitespace is right for a sentence somebody typed and wrong
        # for a traceback: its FRAMES are the part carrying the file and
        # the line number, and flattened into one line they are still
        # parseable and much harder to read. `text` stays the collapsed
        # form, because that is what the log and the store want.
        result = generate(raw if body.error else text, name, files, rid)
    except _Stopped:
        # The client called it off and is not listening. Say so plainly,
        # log nothing as a failure -- the app is not broken, somebody
        # changed their mind -- and drop the id so a re-used one does not
        # kill the next request.
        STOPPED.discard(rid)
        print("[friend] stopped %s" % rid, flush=True)
        return {"stopped": True, "files": {}, "note": ""}
    except Exception as exc:      # noqa: BLE001
        status = 502
        try:
            import anthropic
            if isinstance(exc, anthropic.RateLimitError):
                status = 429
            elif isinstance(exc, anthropic.AuthenticationError):
                status = 503
        except Exception:
            pass
        print("[friend] %s: %s" % (type(exc).__name__, exc), flush=True)
        store.add(ip=ip, who=who, app=name, request=text, parent=parent,
                  kind=kind,
                  ok=False, why="%s: %s" % (type(exc).__name__, exc),
                  model=MODEL, secs=round(time.time() - started, 1))
        raise HTTPException(status_code=status,
                            detail="Could not write that one. Try again.") \
            from exc

    # EVERY generation is a row, the failures included: what people ask
    # for and do not get is the more interesting half of "what is this
    # for".
    rid = store.add(ip=ip, who=who, app=name, request=text, parent=parent,
                    kind=kind,
                    ok=result["ok"], why=result["why"],
                    # THE CODE THAT FAILED IS KEPT TOO. It used to be
                    # stored only on success -- so the one row anybody
                    # would ever want to read, the one that broke, was
                    # the one row with nothing in it. `raw_code` is what
                    # was compiled, whether or not it became a file.
                    code=(result["files"].get("main.py", "")
                          or result.get("raw_code", "")),
                    files=result["files"], assets=result["assets"],
                    note=result["note"], model=MODEL,
                    secs=round(time.time() - started, 1),
                    tokens=result["tokens"],
                    edits=result.get("edits") or None,
                    sent=result.get("sent"),
                    answer=result.get("answer"), stop=result.get("stop"))

    if result.get("declined"):
        # STILL A 422 WITH A `detail`: every Tulip already out there
        # prints that sentence ("no luck: I can't make..."), where a 200
        # with no files reads "nothing came back". `declined` is for the
        # ones that know to say it as friend talking.
        return JSONResponse(status_code=422,
                            content={"detail": result["why"],
                                     "declined": True})
    if not result["ok"]:
        raise HTTPException(status_code=422,
                            detail="Could not write that one: %s"
                                   % result["why"])
    return {"ok": True, "id": rid, "app": name, "files": result["files"],
            # The pictures, base64'd, as `{"ship.png": "<b64>"}` — written
            # into the app folder beside main.py. Text and bytes stay in
            # separate fields; see `generate`.
            "binaries": result["binaries"],
            "note": result["note"], "assets": result["assets"],
            "problems": result["problems"], "model": MODEL,
            "remaining_today": max(0, PER_IP_PER_DAY - (mine + 1))}
