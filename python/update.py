"""Is there a newer Tulip, and how this machine takes one.

The PROTOCOL half of settings' Update tab -- the drawing stays in the
app, this stays importable by anything (the prompt's `tulip.upgrade()`
when it grows, a test with no screen). One GET of `latest.json` off the
firmware mirror answers "what is newest"; `ui.version_tuple` answers
"is that newer than me"; and what to DO about it depends entirely on
which machine this is:

  web      a reload IS the upgrade -- the page is deployed per merge and
           index.html is no-store, so tulip.reboot() lands in the new
           build. Nothing to download.
  desktop  running from the .app: download the notarized zip, verify its
           sha against the manifest, expand it, and swap the bundle from
           a helper script that waits for this process to die. Running
           from a checkout (`make run`): git pull is the upgrade, and
           this module says so instead of pretending.
  device   the 16 MiB EV boards have no room for two firmware copies
           (CLAUDE.md, the OTA story), so the answer is the zip's URL
           and a USB cable. The day product hardware has A/B slots,
           this is where the streamed esp_ota write goes.
  ios      TestFlight owns delivery; the tab only reports.

THE MIRROR, NOT THE GITHUB RELEASE, because the repo is private and a
release asset needs auth a Tulip has not got. `latest.json` is served
no-store, so a check is never a cached answer.
"""
import sys

import net
import ui
import worldnet

ORIGIN = "https://tulip5-firmware.vercel.app"
MANIFEST = ORIGIN + "/latest.json"

# /tmp on purpose: the download and the expanded app must NOT land in
# the user's drawer (fs.setup chdir'd there), and /tmp survives exactly
# long enough -- the swap script reads it seconds after this process
# exits.
ZIP_TMP = "/tmp/tulip5-update.zip"
DIR_TMP = "/tmp/tulip5-update"
SWAP_SH = "/tmp/tulip5-swap.sh"

# What each stamped TARGET downloads. desktop maps to the mac zip; the
# two boards map to their own; web and ios map to nothing because their
# delivery is not a file this module fetches.
_ZIPS = {"desktop": "macos", "TULIP_P4": "esp32-p4", "TULIP_P4X": "esp32-p4x",
         "windows": "windows"}


def mine():
    """This machine's VERSION or "" -- worldnet.built_on IS this
    question (the upload tag and the update check must never disagree
    about what version this machine is)."""
    return worldnet.built_on()


def target():
    try:
        import build_info
        return getattr(build_info, "TARGET", "") or ""
    except ImportError:
        return ""


def build_line():
    """The 'this tulip' row: the banner's facts without the greeting."""
    try:
        import build_info
    except ImportError:
        return "no build stamp - a checkout that has not built"
    bits = []
    if getattr(build_info, "VERSION", None):
        bits.append(build_info.VERSION)
    bits.append("built " + build_info.BUILD)
    if build_info.COMMIT:
        bits.append(build_info.COMMIT)
    if build_info.TARGET:
        bits.append(build_info.TARGET)
    return "   ".join(bits)


def check(done):
    """One GET, one comparison. `done(info)` from a later tick with:

      ok        the manifest arrived and parsed
      error     why not, when not
      latest    the mirror's version string
      newer     strictly newer than this machine, both sides parseable
      mine      this machine's version ("" on a dev checkout)
      manifest  the whole parsed manifest, for download()

    `newer` is False whenever either side cannot be parsed -- a dev
    checkout has no version to be older THAN, and a wrong "upgrade!"
    teaches people to ignore the real one (the world tab's rule).
    """
    def landed(r):
        if not r.ok:
            done({"ok": False, "newer": False, "latest": "", "mine": mine(),
                  "manifest": None,
                  "error": r.error or ("HTTP %s" % r.status)})
            return
        try:
            man = r.json()
        except ValueError:
            done({"ok": False, "newer": False, "latest": "", "mine": mine(),
                  "manifest": None, "error": "the manifest did not parse"})
            return
        latest = man.get("version") or ""
        lt = ui.version_tuple(latest)
        mt = ui.version_tuple(mine())
        done({"ok": True, "error": None, "latest": latest, "mine": mine(),
              "newer": lt is not None and mt is not None and lt > mt,
              "manifest": man})
    return net.get(MANIFEST, done=landed, timeout_ms=20000)


def zip_url(man):
    """The download for THIS machine, or None where downloading is not
    how this machine updates (web, ios, an unstamped checkout)."""
    key = _ZIPS.get(target())
    if target() == "linux":
        # one AppImage per architecture: "linux-x86_64", "linux-aarch64"
        try:
            import os
            key = "linux-" + os.uname().machine
        except (ImportError, AttributeError):
            key = None
    t = (man or {}).get("targets", {}).get(key) if key else None
    return (ORIGIN + "/" + t["file"]) if t else None


def app_dir():
    """The .app this process is running from, or None.

    TULIP_APP_DIR is exported by macos/launch.sh, so its absence means
    `make run` from a checkout -- a machine git updates, not this. The
    checks after it are the guard on the DESTRUCTIVE half: the swap
    script removes this directory, so nothing less than a real bundle
    with our binary in it (and no quote a shell could trip on) may name
    itself the target.
    """
    if sys.platform != "darwin":
        return None
    import os
    d = getattr(os, "getenv", lambda _k: None)("TULIP_APP_DIR")
    if not d or not d.endswith(".app") or "'" in d:
        return None
    try:
        os.stat(d + "/Contents/MacOS/micropython")
    except OSError:
        return None
    return d


def download(man, done):
    """Fetch this machine's zip to ZIP_TMP. Returns the request; the
    caller polls `.progress()` for the bar and gets `done(r)` when it
    lands. Five minutes of ceiling, because net's timeout is an overall
    deadline and 6 MB over a hotspot is slow, not stuck."""
    url = zip_url(man)
    if url is None:
        raise ValueError("no download for target %r" % target())
    return net.get(url, into=ZIP_TMP, done=done, timeout_ms=300000)


def _sha_file(path):
    import hashlib
    import binascii
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(16384)
            if not b:
                break
            h.update(b)
    return binascii.hexlify(h.digest()).decode()


def install_macos(man):
    """Verify, expand, stage the swap, and EXIT. Returns an error
    sentence when something refused; raises SystemExit when it worked
    -- which unwinds out of `import tulip` (the crash handler nets
    Exception, deliberately not BaseException) and ends the process,
    which is what the swap script is waiting for.

    The script moves the old bundle ASIDE before the new one in, and
    puts it back if the move fails: better the old app than none. It
    matches the running process by the bundle's own binary path, so a
    second Tulip from a different bundle does not hold the swap open.
    """
    import os
    t = man["targets"]["macos"]
    got = _sha_file(ZIP_TMP)
    if got != t["sha256"]:
        return "the download did not verify - try the check again"
    app = app_dir()
    if app is None:
        return "not running from the .app"
    os.system("rm -rf '%s'" % DIR_TMP)
    if os.system("ditto -x -k '%s' '%s'" % (ZIP_TMP, DIR_TMP)) != 0:
        return "could not expand the update"
    # whichever .app the zip holds: the bundle was "Tulip 5.app" before
    # the product was named Tulip 2, and the swap below keeps the name
    # the installed copy already has
    apps = [n for n in os.listdir(DIR_TMP) if n.endswith(".app")]
    if len(apps) != 1:
        return "the update zip is not the app"
    new = DIR_TMP + "/" + apps[0]
    try:
        os.stat(new + "/Contents/MacOS/micropython")
    except OSError:
        return "the update zip is not the app"
    with open(SWAP_SH, "w") as f:
        f.write("#!/bin/sh\n"
                "# written by tulip5's update.py - swaps the .app and"
                " relaunches\n"
                "for i in $(seq 1 240); do\n"
                "  pgrep -f '%(app)s/Contents/MacOS/micropython'"
                " >/dev/null || break\n"
                "  sleep 0.5\n"
                "done\n"
                "old=\"/tmp/tulip5-old-$$.app\"\n"
                "mv '%(app)s' \"$old\" || exit 1\n"
                "if mv '%(new)s' '%(app)s'; then\n"
                "  rm -rf \"$old\" '%(zip)s'\n"
                "else\n"
                "  mv \"$old\" '%(app)s'\n"
                "fi\n"
                "open '%(app)s'\n"
                % {"app": app, "new": new, "zip": ZIP_TMP})
    os.system("nohup /bin/sh %s >/dev/null 2>&1 &" % SWAP_SH)
    raise SystemExit
