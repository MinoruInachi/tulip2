"""A canonical short ID per sprite: `2d/Tiny Town/Tiles/tile_0106.png` -> `K7QM4`.

**THE FILE NAME IS NOT A NAME.** Kenney ships 31 different files called
`tile_0106.png` and exactly one of them is a slice of pizza; `name_of()`
turns all 31 into `TILE_0106`, which is what atlas shows and what
somebody then types back at friend. So "use TILE_0106" is not an
instruction, it is a coin toss between 31 pictures — and the model,
searching by that name, picks whichever has the shortest path and is
never wrong by its own lights.

An ID is the thing you can say out loud. Five characters, stable, and
unique across the whole library.

WHY A HASH OF THE PATH and not a counter. A counter is assigned in the
order the generator happened to walk the disk, so inserting one sprite
renumbers everything after it — and an ID somebody wrote in a note, or
that friend remembered from a previous session, silently starts pointing
at a different picture. A hash is a pure function of the path, so a
sprite's ID is the same on every machine that ever builds this index,
with no state carried between builds.

WHY THE INDEX STILL STORES IT, given that. Two reasons and both are
about the future: the collision probes below depend on what else is in
the library at bake time, and an algorithm change here must never
invalidate IDs that are already in circulation. The generator keeps
whatever the index already has, exactly the way it keeps the colour
column — so this file decides what a NEW sprite is called and nothing
else.

THE ALPHABET DROPS I, O, 0 and 1, which is Crockford's rule and it is
here for Crockford's reason: these get read aloud and typed back. That
leaves 32 characters, so five of them is 33.5M codes for 39,713
sprites — measured, 23 of them collide and take a probe, and the other
39,690 are a pure function of their own path.
"""

import hashlib

# Digits 2-9 and A-Z without I or O. 32 characters.
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
LENGTH = 5


def _code(seed: bytes) -> str:
    h = hashlib.sha256(seed).digest()
    n = int.from_bytes(h[:8], "big")
    out = []
    for _ in range(LENGTH):
        out.append(ALPHABET[n % len(ALPHABET)])
        n //= len(ALPHABET)
    return "".join(out)


def code_for(path: str, probe: int = 0) -> str:
    """The ID this path wants. `probe` is the collision escape hatch.

    **EVERY ID CONTAINS A DIGIT, and that is not decoration — it is what
    makes `looks_like_id` sound.** Without it the alphabet is 24 letters
    and 8 digits, so (24/32)^5 = 23.7% of codes come out all-letters:
    measured on the real library, 9,657 of 39,713. Those cannot be told
    apart from an ordinary five-letter word, so `looks_like_id` refused
    them — and a quarter of the library became unreachable by the very
    name atlas prints under it. `GVVBT` resolved to nothing at all.

    Rejection sampling rather than forcing a digit into a fixed slot,
    which would bias the shape of every id; 76% pass first time. What it
    buys is worth more than the 24% of the space it gives up: no English
    word can ever be mistaken for an id, and no id can ever be missed,
    both by construction rather than by a lookup that might be stale.
    """
    seed = path.encode("utf-8")
    if probe:
        seed += b"\x00" + str(probe).encode("ascii")
    n = 0
    while True:
        c = _code(seed if not n else seed + b"#" + str(n).encode("ascii"))
        if any(ch.isdigit() for ch in c):
            return c
        n += 1


def assign(paths, taken: dict | None = None) -> dict:
    """path -> id for everything in `paths` that has not got one.

    `taken` is {path: id} already in circulation; it is returned extended
    rather than replaced, and an existing id is NEVER reassigned. Paths
    are walked SORTED, so a build from scratch on any machine resolves
    the collisions in the same order and lands on the same answers.
    """
    out = dict(taken or {})
    used = set(out.values())
    for path in sorted(paths):
        if path in out:
            continue
        probe = 0
        while True:
            c = code_for(path, probe)
            if c not in used:
                break
            probe += 1
        out[path] = c
        used.add(c)
    return out


def looks_like_id(s: str) -> bool:
    """Is this word an ID rather than a search term?

    Five characters, all in the alphabet, and at least one digit —
    which `code_for` guarantees, so this is EXACT and not a heuristic.
    Without the digit test, real words of the right
    length get eaten — the library has sprites whose paths contain
    `stone`, `chest`, `arrow`... and a search for `chest` that silently
    became an exact-ID lookup returning nothing is the worst kind of
    wrong answer, because it looks like the art is not there.
    """
    if len(s) != LENGTH:
        return False
    up = s.upper()
    return (all(c in ALPHABET for c in up)
            and any(c.isdigit() for c in up))


def normalise(s: str) -> str:
    return (s or "").strip().upper()
