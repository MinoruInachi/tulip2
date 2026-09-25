"""The operator's key — ONE secret, two ways to present it, one gate.

**WHY THIS IS ITS OWN MODULE.** There were two admin tokens
(`FRIEND_ADMIN_TOKEN`, `WORLD_ADMIN_TOKEN`), two gates spelled out in two
services, and — since the panels merged — one page that has to reach
both. Two secrets for one person is two things to rotate and two things
to get wrong; `_is_admin`'s own note in world_api already says a gate
spelled out per route is a gate somebody forgets to spell, and this is
that rule one level up.

**`TULIP2_ADMIN_TOKEN` IS THE NAME, and the old ones still work.** The
fallback is not politeness: these are live services with live variables,
and a deploy that lands before the variable is set must not lock the
operator out of the panel that would let them fix it. Set
`TULIP2_ADMIN_TOKEN` on both services and the fallbacks stop mattering.

**TWO WAYS IN, because two kinds of caller.**

  * `Authorization: Basic admin:<token>` — a BROWSER. The whole reason
    the panel uses Basic rather than a token box is that the browser then
    attaches the credential to every request the page makes on its own,
    so each fetch under /admin is gated with no JavaScript holding a
    secret and no token in a URL (a URL ends up in a screenshot —
    dashboard.html's own rule). It also means the panel can be proxied
    onto tulip.computer/2/admin and still authenticate, which a
    localStorage token could not do across origins.
  * `X-Admin-Token: <token>` — a SCRIPT. tools/world_backfill.py and
    `worldnet.upload_as` already speak this and are not browsers; asking
    them to learn Basic auth would buy nothing.

**A SERVICE WITH NO TOKEN SET HAS NOT GROWN A DOOR.** It answers 503 and
says so, rather than defaulting open or defaulting to some value in the
source. That is world's existing posture and it is the only safe one for
a thing that can delete somebody's account.

Comparisons are `hmac.compare_digest` on both halves, which is the habit
rather than a real threat model here — the username is a constant and the
token is 32 random bytes.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import os

from fastapi import HTTPException, Request

# The username is fixed. It is not a second secret and pretending it is
# would only mean an operator with two things to remember.
USER = "admin"

REALM = "Tulip 2 admin"

# Where the panel lives, for the services' own /dashboard redirects.
ADMIN_URL = os.getenv("TULIP2_ADMIN_URL", "https://tulip.computer/2/admin")


def token(fallback_env: str = "") -> str:
    """The admin secret, or "" — which means the door is not there."""
    tok = os.getenv("TULIP2_ADMIN_TOKEN", "")
    if not tok and fallback_env:
        tok = os.getenv(fallback_env, "")
    return tok


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _from_basic(header: str) -> str:
    """The password out of an `Authorization: Basic` header, or "".

    A malformed header is "" rather than an exception: it arrives from
    the internet, and every wrong shape means the same thing — this is
    not the operator.
    """
    kind, _, blob = (header or "").partition(" ")
    if kind.lower() != "basic" or not blob:
        return ""
    try:
        who, _, pw = base64.b64decode(blob.strip(), validate=True) \
            .decode("utf-8", "replace").partition(":")
    except (binascii.Error, ValueError):
        return ""
    return pw if _same(who, USER) else ""


def is_admin(request: Request, fallback_env: str = "") -> bool:
    want = token(fallback_env)
    if not want:
        return False
    got = request.headers.get("x-admin-token", "") \
        or _from_basic(request.headers.get("authorization", ""))
    return bool(got) and _same(got, want)


def require(request: Request, fallback_env: str = "",
            browser: bool = False) -> None:
    """403, or 401-with-a-challenge for a page a person is opening.

    THE DIFFERENCE MATTERS AND IT IS THE WHOLE UX. A 401 carrying
    `WWW-Authenticate` is what makes the browser put up its own username
    and password box; a 403 is a dead end with no way to offer the
    credential. So the PAGE and the routes it calls send 401, and a
    route only a script uses sends 403 — a script that gets a challenge
    it cannot answer would otherwise retry a prompt nobody can see.
    """
    if is_admin(request, fallback_env):
        return
    if not token(fallback_env) and browser:
        # THE PANEL SAYS WHY AND THE API ROUTES DO NOT, which is the one
        # place these two differ. A person opening the panel is the
        # operator, and "there is no token set on this service" is the
        # sentence that saves them an hour of typing a password that was
        # never going to work. A script calling a write route is not
        # owed that: 403 whatever the reason, so a probe cannot tell an
        # unconfigured service from a wrong guess.
        raise HTTPException(
            status_code=503,
            detail="No admin token is set on this service, so there is no "
                   "admin here. Set TULIP2_ADMIN_TOKEN and redeploy.")
    if browser:
        raise HTTPException(
            status_code=401, detail="Sign in as %s." % USER,
            headers={"WWW-Authenticate": 'Basic realm="%s", charset="UTF-8"'
                                         % REALM})
    raise HTTPException(status_code=403, detail="Admin token required")
