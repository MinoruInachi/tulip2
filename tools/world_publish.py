"""Publish worldapps/ to TULIP WORLD as the `shorepine` account.

    make world-publish                        # dry run: build, shoot, print
    make world-publish ARGS=--apply           # ...and upload
    python3 tools/world_publish.py --apply rally tracker    # just these
                # ...which are also posted in the Discord channel; a
                # bare run is not, unless --announce (and --quiet stops
                # a named one)
    python3 tools/world_publish.py --register               # once, ever

worldapps/ is where the apps that used to ship in the launcher live now:
kept in this repo as source, not frozen into any build, and put on the
board by this script so anybody can download them. **The repo is the
source of truth and the board is a copy** — edit here, run this, and
the board catches up; re-uploading a name replaces the previous upload
(worldstore's newest-of-a-name rule), so a refresh leaves no duplicates.

What goes up for each app is a FOLDER, the shape friend writes and
World sends:

    rally/main.py           worldapps/rally.py, verbatim
    rally/icon.png          tools/gen_app_icons.py --png rally
    rally/pipes_assets.py   ...for the few that import a generated table

The EXTRAS table below is those few. A table a shipped app does not
import is no longer frozen anywhere, so an app that needs one has to
carry it or it will not start on a board or in a browser — the desktop
would never notice, since build/gen is on its path.

**EVERY APP IS RUN FIRST, ON ONE BOOTED TULIP**, and photographed:
`appshot.shoot`, the same check and the same picture the World app takes
when a person uploads — world_backfill.py's arrangement exactly. An app
that will not run is REPORTED and, with --apply, NOT uploaded: this is
the official account, and a broken app under it is worse than a missing
one.

Uploads go through the operator's route (`/api/world/admin/upload`, the
admin token from .env) rather than by signing in as shorepine, so the
account's password is only ever needed by a person. `--register` makes
the account once and writes that password into .env as
SHOREPINE_WORLD_PASSWORD, which is the only copy.
"""
import argparse
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MPY = os.path.join(ROOT, "micropython/ports/unix/build-standard/micropython")
DEFAULT_SERVER = "https://tulip-world-production.up.railway.app"
OWNER = "shorepine"
ENV = os.path.join(ROOT, ".env")
STAGE = os.path.join(ROOT, "build/worldpub")

# What each app says on the board. Short: the board shows a line.
DESCR = {
    "acid":      "an acid loop and a picture that dances to it, made for "
                 "sharing your screen",
    "xmas":      "a drive through the snow at night, to Jingle Bells",
    "amyload":   "a sprite on the move beside a rising Juno chord, and "
                 "what every step of it costs the machine",
    "nodes":     "a touch node editor: oscillators, a mixer and patch cords",
    "paint":     "a multitouch scribble pad, for looking at the touchscreen",
    "pipes":     "Pipe Dream: lay the pipe before the water gets there",
    "rally":     "Rally 1000 - Mille Bornes against the Pilot",
    "recycle":   "a 90s breakbeat slicer - put .wav loops in breaks/",
    "space":     "the sprite demo: a ship, a starfield, Kenney's art",
    "tempo":     "a light on every beat of the audio input, and a kick "
                 "with it",
    "textscale": "surfer.text_image, watched working",
    "track":     "Super Sprint in a diorama: four cars in 3D, one of them "
                 "yours",
    "tracker":   "a four-channel pattern tracker, all of it text",
}

# Generated tables an app imports, which nothing ships any more.
EXTRAS = {
    "xmas": ["assets/xmas/%s.glb" % m for m in (
        "tree-snow-a", "tree-snow-b", "tree-snow-c", "tree-decorated-snow",
        "snowman-hat", "present-a-cube", "reindeer", "lantern", "sled",
        "train-locomotive", "snowflake-a")],
    "pipes": ["build/gen/pipes_assets.py"],
    "track": ["build/gen/track_models.py"],
    "space": ["surfer/bindings/surfer/examples/space_assets.py"],
}

# Runs inside the booted Tulip: shoot every staged folder, write what
# came back. world_backfill's driver with the jobs coming from here.
DRIVER = r'''
import json
import os
import sys

import appshot

work = os.getenv("PUBLISH_WORK")
out = []
for name in json.loads(open(work + "/jobs.json").read()):
    folder = work + "/" + name
    rec = {"name": name, "app": appshot.looks_like_app(folder),
           "shot": None, "note": ""}
    if rec["app"]:
        png, note = appshot.shoot(folder)
        rec["note"] = note
        if png is not None:
            with open(work + "/" + name + ".shot.png", "wb") as f:
                f.write(png)
            rec["shot"] = name + ".shot.png"
    else:
        rec["note"] = "does not look like an app"
    out.append(rec)
with open(work + "/found.json", "w") as f:
    f.write(json.dumps(out))
# stdout, not print: print is the on-glass console once tulip is up
sys.stdout.write("PUBLISH-DONE %d\n" % len(out))
'''


def read_env():
    env = {}
    try:
        for line in open(ENV):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                env[k.strip()] = v.strip()
    except OSError:
        pass
    return env


def post(url, body=b"", headers=None, timeout=180):
    req = urllib.request.Request(url, data=body, headers=headers or {},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def register(server):
    """Make the shorepine account, once, and keep its password in .env."""
    env = read_env()
    if env.get("SHOREPINE_WORLD_PASSWORD"):
        sys.exit("SHOREPINE_WORLD_PASSWORD is already in .env -- the "
                 "account was made; nothing to do")
    pw = secrets.token_urlsafe(18)
    body = json.dumps({"name": OWNER, "password": pw,
                       "about": "Official apps from the people who make "
                                "Tulip."}).encode()
    code, said = post(server + "/api/world/register", body,
                      {"Content-Type": "application/json"})
    if code != 200:
        sys.exit("register failed: %d %s" % (code, said[:200]))
    # Written BEFORE anything else can fail: this is the only copy.
    with open(ENV, "a") as f:
        f.write("SHOREPINE_WORLD_PASSWORD=%s\n" % pw)
    print("registered %s on %s; password saved to .env as "
          "SHOREPINE_WORLD_PASSWORD" % (OWNER, server))


def stage(names):
    """Build each app's folder under build/worldpub/. -> [name]"""
    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(STAGE)
    for n in names:
        d = os.path.join(STAGE, n)
        os.makedirs(d)
        shutil.copy(os.path.join(ROOT, "worldapps", n + ".py"),
                    os.path.join(d, "main.py"))
        for rel in EXTRAS.get(n, ()):
            src = os.path.join(ROOT, rel)
            if not os.path.exists(src):
                sys.exit("%s needs %s -- run it through `make world-publish`"
                         % (n, rel))
            shutil.copy(src, d)
        subprocess.run([sys.executable,
                        os.path.join(ROOT, "tools/gen_app_icons.py"),
                        os.path.join(ROOT, "assets/kenney-picks"),
                        "--png", n, os.path.join(d, "icon.png")], check=True)
    return names


def shoot(names):
    """Run every staged folder on one Tulip. -> {name: record}"""
    with open(os.path.join(STAGE, "jobs.json"), "w") as f:
        f.write(json.dumps(names))
    drv = os.path.join(STAGE, "driver.py")
    with open(drv, "w") as f:
        f.write(DRIVER)
    # The SHIPPED path, deliberately without worldapps/: the folder must
    # run on what a Tulip actually has, which is the point of the check.
    mp_path = ":".join([
        ".frozen",
        os.path.join(ROOT, "amy"),
        os.path.join(ROOT, "python"),
        os.path.join(ROOT, "apps"),
        os.path.join(ROOT, "build/gen"),
        os.path.join(ROOT, "surfer/bindings/surfer"),
    ])
    home = os.path.join(STAGE, ".home")
    os.makedirs(home, exist_ok=True)
    env = dict(os.environ, MICROPYPATH=mp_path, PUBLISH_WORK=STAGE,
               TULIP_STDIN="0", TULIP_HOME=home,
               SURF_REPL_FEED="exec(open('%s').read())\n" % drv)
    r = subprocess.run([MPY, "-X", "heapsize=64m", "-c", "import tulip"],
                       cwd=os.path.join(ROOT, "surfer"), env=env,
                       capture_output=True, text=True)
    if "PUBLISH-DONE" not in r.stdout:
        print("exit status %d" % r.returncode)
        print(r.stdout[-3000:])
        print(r.stderr[-3000:])
        sys.exit("the Tulip run did not finish")
    found = json.loads(open(os.path.join(STAGE, "found.json")).read())
    return dict((f["name"], f) for f in found)


def tar_folder(name):
    """The folder as ustar, rooted at its own name -- what worldnet's
    untar expects and strips on the way down."""
    buf = io.BytesIO()
    d = os.path.join(STAGE, name)
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for fn in sorted(os.listdir(d)):
            t.add(os.path.join(d, fn), arcname=name + "/" + fn,
                  recursive=False)
    return buf.getvalue()


def version():
    sys.path.insert(0, os.path.join(ROOT, "build/gen"))
    try:
        import build_info
        return getattr(build_info, "VERSION", "") or ""
    except ImportError:
        return ""


def upload(server, token, name, rec, quiet=False):
    hdr = {"X-Admin-Token": token, "Content-Type": "application/octet-stream"}
    q = {"owner": OWNER, "name": name, "kind": "folder",
         "descr": DESCR.get(name, ""), "app": "1", "built_on": version()}
    if quiet:
        q["quiet"] = "1"            # no post in the Discord channel
    q = urllib.parse.urlencode(q)
    code, said = post("%s/api/world/admin/upload?%s" % (server, q),
                      tar_folder(name), hdr)
    if code != 200:
        return "upload %d %s" % (code, said[:160].decode("utf-8", "replace"))
    item = json.loads(said)["id"]
    notes = ["#%d" % item]
    icon = open(os.path.join(STAGE, name, "icon.png"), "rb").read()
    extras = [("icon", icon)]
    if rec.get("shot"):
        extras.append(("shot", open(os.path.join(STAGE, rec["shot"]),
                                    "rb").read()))
    for what, body in extras:
        code, said = post("%s/api/world/item/%d/%s" % (server, item, what),
                          body, hdr)
        notes.append("%s %s" % (what, "ok" if code == 200 else code))
    return " ".join(notes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("apps", nargs="*", help="default: all of worldapps/")
    ap.add_argument("--server", default=os.getenv("WORLD_SERVER",
                                                  DEFAULT_SERVER))
    ap.add_argument("--apply", action="store_true",
                    help="upload (default is a dry run)")
    ap.add_argument("--quiet", action="store_true",
                    help="do not post the uploads in the Discord channel")
    ap.add_argument("--announce", action="store_true",
                    help="post them even when publishing everything")
    ap.add_argument("--register", action="store_true",
                    help="make the shorepine account, once")
    args = ap.parse_args()

    if args.register:
        return register(args.server)

    have = sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "worldapps"))
                  if f.endswith(".py"))
    names = args.apps or have
    for n in names:
        if n not in have:
            sys.exit("no worldapps/%s.py" % n)
        if n not in DESCR:
            sys.exit("%s has no description in DESCR" % n)

    env = read_env()
    token = (os.getenv("TULIP2_ADMIN_TOKEN") or env.get("TULIP2_ADMIN_TOKEN")
             or env.get("WORLD_ADMIN_TOKEN", ""))
    if args.apply and not token:
        sys.exit("--apply needs TULIP2_ADMIN_TOKEN (in .env)")
    if not os.path.exists(MPY):
        sys.exit("no micropython here -- run `make mac` first")

    # THE DISCORD CHANNEL HEARS ABOUT APPS YOU NAMED, and not about a
    # bare run: publishing everything is a refresh of twenty rows, which
    # is no news, where `world_publish.py --apply xmas` is somebody
    # putting one thing up. --quiet and --announce override either way.
    quiet = args.quiet or (not args.apps and not args.announce)

    stage(names)
    print("running %d apps on a Tulip ...\n" % len(names))
    found = shoot(names)
    ok = []
    for n in names:
        rec = found.get(n, {})
        good = rec.get("app") and rec.get("shot")
        mark = "ok  " if good else "FAIL"
        print("  %s %-10s %s" % (mark, n, rec.get("note") or ""))
        if good:
            ok.append(n)
    print("\n%d of %d ran and gave a picture; folders in %s"
          % (len(ok), len(names), os.path.relpath(STAGE, ROOT)))
    if not args.apply:
        print("dry run -- nothing uploaded. ARGS=--apply to publish.")
        return
    print("\npublishing to %s as %s\n" % (args.server, OWNER))
    for n in ok:
        print("  %-10s %s" % (n, upload(args.server, token, n, found[n],
                                         quiet)))
    bad = [n for n in names if n not in ok]
    if bad:
        print("\nNOT uploaded (did not run): %s" % " ".join(bad))
        sys.exit(1)


if __name__ == "__main__":
    main()
