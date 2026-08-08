"""Vendor the AMYboard generator's best sketches into friend's corpus.

`server/refdocs/sketches/` is the `music` reference category: complete,
human-curated sound-design programs — basslines, drum machines, ambient
pads — the one kind of example friend's own corpus (UI apps with a
little sound in them) cannot provide. The source is AMYboard World's
public API, and the selection is whatever its maintainers have tagged
`featured` or `official`: curation is theirs, this script only fetches.

Vendored rather than fetched at request time for amy_docs' reason (see
server/reference.py): a deploy has no tulipcc checkout and no business
depending on another service being up. Re-run via `make friend-refresh`
when the featured set has moved; the directory is wiped first, so a
sketch UNtagged upstream disappears here too rather than lingering.

The sketches are AMYboard dialect (`amy.send(synth=N, ...)`,
`loop(step)`, `import amyboard`). That is fine ON PURPOSE: what friend
mines them for is the sound design — patches, envelope times, filter
numbers, note choices — and the translation table in
server/amy_guidance.md maps the plumbing. Rewriting 38 sketches into
tulip5 idiom by hand would be 38 chances to break a sound nobody here
can verify by ear.

Public endpoints, no token: the download route is the same one the
AMYboard web editor uses.
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

BASE = "https://tulipcc-production.up.railway.app/api/amyboardworld"
DEST = Path(__file__).resolve().parents[1] / "server" / "refdocs" / "sketches"
TAGS = ("featured", "official")

# A filename off the network is written to disk, so it is checked the
# way worldnet checks one: a plain name, no separators, and it must
# still be a .py when it lands.
_NAME = re.compile(r"^[A-Za-z0-9._ -]{1,80}\.py$")


def _get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def main() -> int:
    items: dict[str, dict] = {}          # filename -> row; official wins ties
    for tag in TAGS:
        rows = json.loads(_get("%s/files?tag=%s" % (BASE, tag)))
        if isinstance(rows, dict):
            rows = rows.get("items") or rows.get("files") or []
        for row in rows:
            name = row.get("filename") or row.get("name") or ""
            if not _NAME.match(name) or ".." in name:
                print("skipped (name): %r" % name)
                continue
            items.setdefault(name, row)
    if not items:
        print("nothing came back — refusing to wipe the vendored set")
        return 1

    DEST.mkdir(parents=True, exist_ok=True)
    for old in DEST.glob("*.py"):
        old.unlink()
    for name, row in sorted(items.items()):
        body = _get("%s/files/%d/download" % (BASE, int(row["id"])))
        (DEST / name).write_bytes(body)
        print("%-32s %6d B  %s" % (name, len(body), row.get("tags")))

    (DEST / "_VENDORED_FROM.txt").write_text(
        "Fetched from %s (tags: %s) by tools/fetch_amyboard_sketches.py\n"
        "— run `make friend-refresh` to update. Do not edit in place.\n"
        % (BASE, ", ".join(TAGS)), encoding="utf-8")
    print("%d sketches -> %s" % (len(items), DEST))
    return 0


if __name__ == "__main__":
    sys.exit(main())
