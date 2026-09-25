"""Tag and photograph the uploads that were already on TULIP WORLD.

    python3 tools/world_backfill.py                       # dry run
    python3 tools/world_backfill.py --apply               # ...and post it
    python3 tools/world_backfill.py --server http://...   # somewhere else

Everything on the board predates the `app` flag and the screenshot, and
neither can be filled in from the server: it never opens an archive (the
zip-slip rule), so it cannot see a `main.py`, and **only a Tulip can
answer "is this an app", because only a Tulip can start one.**

So the work is a loop with a Tulip in the middle of it:

    the board  ->  download each folder  ->  expand it
               ->  ONE booted Tulip runs the lot and photographs them
               ->  post the finding back through the admin route

**ONE TULIP FOR ALL OF THEM, not one per item.** Booting the machine is
seconds and running an app is an eighth of one, so a process per item
would spend all of its time on boots — and, more to the point, running
several apps in one session is the thing that finds the interference a
single run cannot: `ui.smoke` sweeps what each launch made, and if it
did not, item twelve would start with eleven dead slots in the task bar.

**IT NEVER WRITES WITHOUT `--apply`.** The default prints what it found
and posts nothing, because this rewrites rows on a live board holding
other people's work and "what would happen" is the question anybody asks
first.

Two things it deliberately does NOT do:

- **Guess.** A folder with no `main.py`, or one whose `main.py` declares
  no UIScreen, is left exactly as it is — not tagged, not photographed,
  not mentioned again. The predicate is `appshot.looks_like_app`, the
  same one the launcher and the upload panel use, so a backfilled board
  and a freshly uploaded one cannot disagree about what an app is.
- **Demote.** An app that will not run is still tagged `app` with no
  picture, which is `appshot.shoot`'s own rule: what somebody uploaded
  is an app; it is a broken one, and hiding that would hide it from the
  person who could fix it.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MPY = os.path.join(ROOT, "micropython/ports/unix/build-standard/micropython")
DEFAULT_SERVER = "https://tulip-world-production.up.railway.app"

# The driver that runs inside the booted machine. It is written out
# beside the work directory rather than kept in tools/ because it is
# generated against THIS run's paths, and because a file that only ever
# runs under MicroPython sitting in a directory of CPython tools is a
# file somebody will eventually try to lint as CPython.
DRIVER = r'''
import json
import os
import sys

import appshot

work = os.getenv("BACKFILL_WORK")
jobs = json.loads(open(work + "/jobs.json").read())
out = []
for job in jobs:
    folder = work + "/" + job["dir"]
    rec = {"id": job["id"], "name": job["name"], "app": False, "shot": None,
           "note": ""}
    # LOOK BEFORE RUNNING, always. This reads one main.py; the run is
    # what takes over the screen, and a folder of songs must not.
    if appshot.looks_like_app(folder):
        rec["app"] = True
        png, note = appshot.shoot(folder)
        rec["note"] = note
        if png is not None:
            shot = work + "/" + job["dir"] + ".png"
            with open(shot, "wb") as f:
                f.write(png)
            rec["shot"] = job["dir"] + ".png"
    else:
        rec["note"] = "not an app"
    out.append(rec)

with open(work + "/found.json", "w") as f:
    f.write(json.dumps(out))
# stdout, NOT print: tulip rebinds print to the on-glass console at boot,
# so a driver that used it would report into a window nobody is reading.
sys.stdout.write("BACKFILL-DONE %d\n" % len(out))
'''


def get(url, headers=None, timeout=120):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def post(url, body=b"", headers=None, timeout=120):
    req = urllib.request.Request(url, data=body, headers=headers or {},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def safe_dir(name, n):
    """A directory name for a board item. The ID is in it because two
    people may each have a `trippy`, and the board's own name is
    somebody else's string — this one is ours and lands on our disk."""
    keep = "".join(c if (c.isalnum() or c in "-_") else "_" for c in name)
    return "%03d_%s" % (n, keep[:40] or "item")


def expand(tar_bytes, dest):
    """Expand a board folder. Members are checked the way the Tulip's own
    `untar` checks them — a name that climbs out of the destination is
    SKIPPED, not fatal — because this is a stranger's archive and the
    server has never looked inside it."""
    n = 0
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            p = os.path.normpath(m.name)
            if p.startswith("/") or p.startswith("..") or ":" in p:
                print("      skipped a climbing member: %s" % m.name)
                continue
            f = t.extractfile(m)
            if f is None:
                continue
            target = os.path.join(dest, p)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as w:
                w.write(f.read())
            n += 1
    return n


def strip_root(dest):
    """A board tar is rooted at the folder's own name (`trippy/main.py`),
    so expanding it leaves one directory holding everything. Lift it, or
    every path below is off by a level and nothing looks like an app.

    Exactly `worldnet.untar`'s leading-segment strip, from the other
    side — and if the archive is NOT shaped that way, the directory is
    left as it is rather than guessed at."""
    kids = os.listdir(dest)
    if len(kids) != 1:
        return dest
    only = os.path.join(dest, kids[0])
    return only if os.path.isdir(only) else dest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default=os.getenv("WORLD_SERVER",
                                                  DEFAULT_SERVER))
    ap.add_argument("--apply", action="store_true",
                    help="post the findings back (default is a dry run)")
    # ONE SECRET FOR BOTH SERVICES (server/adminauth.py), with the old
    # per-service name still read so a checkout that has been setting
    # WORLD_ADMIN_TOKEN for a year keeps working.
    ap.add_argument("--token",
                    default=os.getenv("TULIP2_ADMIN_TOKEN",
                                      os.getenv("WORLD_ADMIN_TOKEN", "")),
                    help="the admin token; needed only with --apply")
    ap.add_argument("--keep", action="store_true",
                    help="leave the work directory for inspection")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()

    if args.apply and not args.token:
        sys.exit("--apply needs an admin token "
                 "(--token, or TULIP2_ADMIN_TOKEN in the environment)")
    if not os.path.exists(MPY):
        sys.exit("no micropython here — run `make mac` first")

    print("board: %s" % args.server)
    listing = json.loads(get("%s/api/world/files?limit=%d"
                             % (args.server, args.limit)))
    items = listing.get("items") or []
    folders = [i for i in items if i["kind"] == "folder"]
    print("%d items, %d of them folders\n" % (len(items), len(folders)))

    work = tempfile.mkdtemp(prefix="tulip_backfill_")
    try:
        jobs = []
        for n, it in enumerate(folders):
            d = safe_dir(it["name"], n)
            print("  fetching %-24s %8d bytes" % (it["name"], it["bytes"]))
            try:
                blob = get("%s/api/world/item/%d/download"
                           % (args.server, it["id"]))
            except Exception as e:                     # noqa: BLE001
                print("      could not: %s" % e)
                continue
            dest = os.path.join(work, d)
            os.makedirs(dest, exist_ok=True)
            try:
                expand(blob, dest)
            except Exception as e:                     # noqa: BLE001
                print("      not a tar we can read: %s" % e)
                continue
            inner = strip_root(dest)
            if inner != dest:
                # The driver takes ONE relative name, so lift the
                # contents rather than teaching it about two levels.
                for kid in os.listdir(inner):
                    shutil.move(os.path.join(inner, kid),
                                os.path.join(dest, kid))
                os.rmdir(inner)
            jobs.append({"id": it["id"], "name": it["name"], "dir": d})

        with open(os.path.join(work, "jobs.json"), "w") as f:
            f.write(json.dumps(jobs))
        drv = os.path.join(work, "driver.py")
        with open(drv, "w") as f:
            f.write(DRIVER)

        print("\nrunning %d folders on a Tulip ...\n" % len(jobs))
        mp_path = ":".join([
            ".frozen",
            os.path.join(ROOT, "amy"),
            os.path.join(ROOT, "python"),
            os.path.join(ROOT, "apps"),
            os.path.join(ROOT, "build/gen"),
            os.path.join(ROOT, "surfer/bindings/surfer"),
        ])
        env = dict(os.environ, MICROPYPATH=mp_path, BACKFILL_WORK=work,
                   TULIP_STDIN="0",
                   SURF_REPL_FEED="exec(open('%s').read())\n" % drv)
        # cwd is surfer/ for its SDL assets, the way every other driver
        # in this tree runs. The machine boots, the feed runs the driver
        # on frame 5, and the run ends when the driver quits it.
        r = subprocess.run([MPY, "-X", "heapsize=64m", "-c", "import tulip"],
                           cwd=os.path.join(ROOT, "surfer"), env=env,
                           capture_output=True, text=True)
        if "BACKFILL-DONE" not in r.stdout:
            print(r.stdout[-3000:])
            print(r.stderr[-3000:])
            sys.exit("the Tulip run did not finish")

        found = json.loads(open(os.path.join(work, "found.json")).read())
        apps = [f for f in found if f["app"]]
        shots = [f for f in apps if f["shot"]]
        for f in found:
            mark = "APP " if f["app"] else "    "
            pic = ""
            if f["shot"]:
                pic = " %d KB" % (os.path.getsize(
                    os.path.join(work, f["shot"])) // 1024)
            print("  %s%-24s %s%s" % (mark, f["name"], f["note"], pic))
        print("\n%d of %d are apps; %d gave a picture"
              % (len(apps), len(found), len(shots)))

        if not args.apply:
            print("\ndry run — nothing was posted. Add --apply to write it.")
            return

        print()
        head = {"X-Admin-Token": args.token}
        for f in apps:
            body = b""
            if f["shot"]:
                with open(os.path.join(work, f["shot"]), "rb") as fh:
                    body = fh.read()
            code, said = post("%s/api/world/admin/tag/%d?app=1"
                              % (args.server, f["id"]), body,
                              dict(head, **{"Content-Type":
                                            "application/octet-stream"}))
            print("  %-24s %s %s" % (f["name"], code, said[:120].decode(
                "utf-8", "replace")))
    finally:
        if args.keep:
            print("\nwork directory kept: %s" % work)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
