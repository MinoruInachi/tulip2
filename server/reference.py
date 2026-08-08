"""The ground truth Tulip Friend writes against: this repo, read-only.

The generator does not guess an API. It searches and reads the same files
a person would — the API doc, the apps that ship, the modules under
`python/`, and AMY's own docs — and only then writes. That is the whole
difference between a model that invents `surfer.draw_circle()` and one
that finds `image.circle()` because it looked.

Three tools, deliberately the same shape as the AMYboard generator's in
tulipcc, because they work: list to discover, search to locate, read to
understand. What is NOT here is a write tool of any kind: this process
answers HTTP requests from the internet, so every root below is
read-only and every path is checked to be inside one of them before it
is opened. A request can never reach the server's own source, its
environment, or anything off the list — not because the model is
well-behaved, but because `_resolve` refuses.

The corpus lives in the repo the server lives in. That is the reason the
service is here rather than an endpoint on tulipcc's public server: a
sync step is a thing that goes stale, and this way "what the generator
knows" and "what the machine does" are the same commit.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent

# category -> (roots, suffixes). Ordered by how often the answer is in it.
#
# `apps` first because a whole working app is the best possible answer to
# "how do I do this" — it is the shape, the hooks and the house style in
# one file. `api` is the doc every call in it is executed by a test, so
# it cannot rot. `lib` is what an app imports. `amy_docs` is vendored
# (`make friend-refresh`) because the amy submodule is not checked
# out in a deploy.
ROOTS: dict[str, tuple[tuple[Path, ...], tuple[str, ...]]] = {
    "apps": ((REPO / "apps",), (".py",)),
    "api": ((REPO / "docs",), (".md", ".py")),
    "lib": ((REPO / "python",), (".py",)),
    "amy_docs": ((HERE / "refdocs" / "amy",), (".md",)),
    # The AMYboard generator's featured/official sketches, vendored
    # (tools/fetch_amyboard_sketches.py). They are the SOUND DESIGN
    # ground truth this corpus lacked — small, complete, music-first —
    # but they are written in AMYboard's dialect; the translation table
    # in amy_guidance.md says what changes on a Tulip.
    "music": ((HERE / "refdocs" / "sketches",), (".py",)),
}
CATEGORIES = list(ROOTS)

MAX_HITS = 60
# 24k is a whole app (the biggest here is rally at 39k, and the model
# does not need all of it) or most of a doc. It was 60k, which is a
# quarter of a megabyte across four tool turns — and the time that costs
# is the difference between a 13-second answer and a 100-second one.
# Somebody watching a screen feels every second of that.
#
# amy_docs is the one exception: synth.md — the file that defines the
# engine — is 36k, so the flat cap silently cut the last third off the
# ONE document a music request most needs, on every single read. The
# model never knows what it did not see, which is the worst shape a
# truncation can have.
MAX_READ_CHARS = 24000
READ_CAPS = {"amy_docs": 40000}
MAX_QUERY = 200

# Files that are in a root but are not reference material. `tulip.py` is
# the host and `tulip_pye.py` is a whole editor — both are thousands of
# lines an app never needs, and a model that reads one has spent its
# budget on the wrong thing.
SKIP = {"tulip.py", "tulip_pye.py", "vt.py"}


def _files() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for cat, (roots, sufs) in ROOTS.items():
        for root in roots:
            if not root.is_dir():
                continue
            for p in sorted(root.rglob("*")):
                if p.is_file() and p.suffix in sufs and p.name not in SKIP:
                    out.append((cat, p))
    return out


def rel(p: Path) -> str:
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p.relative_to(HERE.parent))


def _resolve(path: str) -> tuple[Path, str] | None:
    """(path, category) for a path the caller asked for, or None if it
    is not in the corpus. The category comes back because the read cap
    is per category (see READ_CAPS).

    Resolved first, THEN checked against the roots, so `../` and symlinks
    cannot walk out. Checking the string before resolving is the classic
    way to get this wrong.
    """
    if not path or len(path) > 300:
        return None
    cand = (REPO / path).resolve()
    for cat, (roots, sufs) in ROOTS.items():
        for root in roots:
            try:
                cand.relative_to(root.resolve())
            except ValueError:
                continue
            if cand.is_file() and cand.suffix in sufs and cand.name not in SKIP:
                return cand, cat
    return None


def list_reference(category: str | None = None) -> dict:
    rows = [(c, p) for c, p in _files() if not category or c == category]
    if not rows:
        return {"content": "No reference files in that category.", "is_error": True}
    lines = ["# Reference files (category  path  size)"]
    for c, p in rows:
        try:
            n = p.stat().st_size
        except OSError:
            n = 0
        lines.append("%-9s %-44s %6d B" % (c, rel(p), n))
    return {"content": "\n".join(lines)}


def search_reference(query: str, category: str | None = None) -> dict:
    q = (query or "").strip()[:MAX_QUERY]
    if len(q) < 2:
        return {"content": "Give a query of at least two characters.",
                "is_error": True}
    pat = re.compile(re.escape(q), re.I)
    hits: list[str] = []
    for c, p in _files():
        if category and c != category:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pat.search(line):
                hits.append("%s:%d: %s" % (rel(p), i, line.strip()[:200]))
                if len(hits) >= MAX_HITS:
                    return {"content": "\n".join(
                        hits + ["…more matches; narrow the query"])}
    if not hits:
        return {"content": "No matches for %r." % q}
    return {"content": "\n".join(hits)}


def read_reference(path: str) -> dict:
    hit = _resolve(path)
    if hit is None:
        return {"content": "Not a reference file: %s. Use list_reference "
                           "to see what exists." % path, "is_error": True}
    p, cat = hit
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"content": "Could not read %s: %s" % (path, exc),
                "is_error": True}
    cap = READ_CAPS.get(cat, MAX_READ_CHARS)
    if len(text) > cap:
        text = text[:cap] + "\n\n…[truncated]"
    return {"content": "# %s\n%s" % (rel(p), text)}


def app_names() -> list[str]:
    """Every app that ships, for the client's picker and for validation."""
    out = []
    d = REPO / "apps"
    if d.is_dir():
        for p in sorted(d.glob("*.py")):
            src = p.read_text(encoding="utf-8", errors="replace")
            # the same test ui.is_app() makes, minus the docstring strip:
            # an app is a class(ui.App), or -- older, still supported --
            # anything that builds a UIScreen
            if "(ui.App)" in src or "ui.UIScreen(" in src:
                out.append(p.stem)
    return out


def app_source(name: str) -> str | None:
    """One shipped app's source, for `friend` to copy into a new folder."""
    if not re.fullmatch(r"[a-z0-9_]{1,32}", name or ""):
        return None
    p = (REPO / "apps" / (name + ".py")).resolve()
    try:
        p.relative_to((REPO / "apps").resolve())
    except ValueError:
        return None
    if not p.is_file():
        return None
    return p.read_text(encoding="utf-8", errors="replace")


TOOL_GUIDANCE = """

REFERENCE TOOLS — use them before writing, do not guess an API.
- list_reference(category?)         what exists
- search_reference(query, category?) where a call/idea actually appears
- read_reference(path)              read one file

Categories: apps (complete working Tulip apps — the best answer to "how
do I do this"), api (docs/tulip5_api.md, every call in it executed by a
test), lib (the modules an app imports: ui, surfer usage, synth, midi,
appdata, appicon), amy_docs (the AMY synth engine: synth.md is the API
— every send() kwarg, the coefficient dicts, envelopes, filters),
music (complete sound-design examples: drum machines, basslines,
ambient pads, arpeggiators — in AMYboard dialect, see the translation
table above).

Read ONE app close to what is being asked for, and look up any call you
are not certain of. Two or three focused lookups, then write.

THE EXCEPTION IS SOUND. If the request involves music or sound at all —
a soundtrack, a drum beat, one sound effect on a collision — do NOT
write the audio from memory: your prior sense of AMY's parameters is
wrong more often than it feels. Search music for a sketch that makes a
sound LIKE the one asked for and read it, and verify any send() kwarg
you did not see there against amy_docs/synth.md. Spending two extra
lookups on sound is always worth it; a wrong kwarg plays nothing and
says nothing.
"""

TOOLS = [
    {
        "name": "list_reference",
        "description": ("List the reference files available: complete Tulip "
                        "apps, the API doc, the library modules, AMY's docs, "
                        "and the music sketches (sound-design examples)."),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": CATEGORIES},
            },
        },
    },
    {
        "name": "search_reference",
        "description": ("Search the reference for a keyword and return "
                        "file:line snippets. Use it to find how a call is "
                        "really used before writing it."),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string", "enum": CATEGORIES},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_reference",
        "description": "Read one reference file in full.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
]


def run_tool(name: str, args) -> dict:
    """Dispatch, and never raise: a tool bug must not break the loop."""
    if not isinstance(args, dict):
        args = {}
    try:
        if name == "list_reference":
            return list_reference(args.get("category"))
        if name == "search_reference":
            return search_reference(args.get("query", ""), args.get("category"))
        if name == "read_reference":
            return read_reference(args.get("path", ""))
    except Exception as exc:  # noqa: BLE001
        return {"content": "Tool error: %s: %s" % (type(exc).__name__, exc),
                "is_error": True}
    return {"content": "Unknown tool: %s" % name, "is_error": True}


if __name__ == "__main__":       # a quick look at what the model will see
    print(list_reference()["content"])
    print()
    print("apps:", ", ".join(app_names()))
    print("repo:", REPO, "exists:", (REPO / "apps").is_dir())
    print("KENNEY_INDEX present:", (HERE / "kenney_index.tsv").is_file())
    print("amy docs:", len(list((HERE / "refdocs" / "amy").glob("*.md")))
          if (HERE / "refdocs" / "amy").is_dir() else 0)
