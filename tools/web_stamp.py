#!/usr/bin/env python3
"""Give the web build's two big files content-addressed names.

THE PROBLEM THIS SOLVES IS A BROWSER THAT WILL NOT LET GO. The wasm is
8 MB and changes only when this repo does, so it wants a one-year
immutable cache — and with a fixed name that is exactly the wrong thing
to ask for: a phone that has loaded `micropython.wasm` once is entitled
to keep it for a year, and no amount of redeploying reaches it. Reported
from an iPhone as a page that would not update; the workaround is a hard
reload, which is not something you can put in a link you are sharing.

So the name carries the CONTENT:

    micropython-3f8a91c22e.mjs
    micropython-3f8a91c22e.wasm

Nothing has to be revalidated, ever, because a different build is a
different URL. Only `index.html` is fetched fresh each visit — it is a
few KB, and it is the one file that says which build this is.

A HASH RATHER THAN A TIMESTAMP, which is the one design choice here.
Both bust the cache; a hash also does NOT bust it when nothing changed,
so a redeploy of an unmodified build leaves every visitor's 8 MB where
it is. A timestamp makes everyone download it again to get the same
bytes.

The two files are stamped with ONE hash, over both of them: they are a
matched pair (the .mjs is the loader for that exact .wasm), and a page
that mixed a new loader with an old binary would fail in a way nobody
could read.

Run from `make web`, so `make web-run` serves exactly what deploys.
Stdlib only — this runs on a build machine with nothing installed.
"""

import hashlib
import os
import re
import sys

MJS = "micropython.mjs"
WASM = "micropython.wasm"
HASH_LEN = 10                 # 40 bits: collisions are not the risk here


def stamp(web_dir):
    mjs = os.path.join(web_dir, MJS)
    wasm = os.path.join(web_dir, WASM)
    index = os.path.join(web_dir, "index.html")
    for p in (mjs, wasm, index):
        if not os.path.exists(p):
            sys.exit("web_stamp: no %s — run `make web` first" % p)

    h = hashlib.sha256()
    for p in (mjs, wasm):
        with open(p, "rb") as f:
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                h.update(chunk)
    tag = h.hexdigest()[:HASH_LEN]
    new_mjs = "micropython-%s.mjs" % tag
    new_wasm = "micropython-%s.wasm" % tag

    # A previous build's pair is dead the moment this one lands: the
    # directory is what gets uploaded, and shipping every wasm we have
    # ever built would be 8 MB apiece for nobody.
    stale = re.compile(r"^micropython-[0-9a-f]{%d}\.(mjs|wasm)$" % HASH_LEN)
    for name in os.listdir(web_dir):
        if stale.match(name) and name not in (new_mjs, new_wasm):
            os.remove(os.path.join(web_dir, name))

    os.replace(mjs, os.path.join(web_dir, new_mjs))
    os.replace(wasm, os.path.join(web_dir, new_wasm))

    with open(index) as f:
        html = f.read()
    # Two literals, both spelled out in the source page so that page
    # still works unstamped (open build/web/index.html before this ran
    # and it loads the plain names).
    subs = [('from "./%s"' % MJS, 'from "./%s"' % new_mjs),
            ('const WASM_URL = "%s"' % WASM,
             'const WASM_URL = "%s"' % new_wasm)]
    for old, new in subs:
        if old not in html:
            sys.exit("web_stamp: index.html has no %r — has the page "
                     "changed shape?" % old)
        html = html.replace(old, new)
    with open(index, "w") as f:
        f.write(html)
    print("→ %s + %s  (content-stamped)" % (new_mjs, new_wasm))
    return tag


if __name__ == "__main__":
    stamp(sys.argv[1] if len(sys.argv) > 1 else "build/web")
