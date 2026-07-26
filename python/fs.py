"""Tulip 5's filesystem: one user directory, on every target.

  desktop  ~/.local/share/tulipcc2  (XDG; ~/Documents/tulipcc2 when there
           is no ~/.local/share — the same fallback tulipcc uses)
  device   /  — nothing to mount. MicroPython's own frozen _boot.py mounts
           the board's `vfs` FAT partition there and formats it on first
           boot; boards/TULIP_P4/partitions-surfer-16MiB.csv already gives
           that partition the 6 MiB left after the 6 MiB app and the 4 MiB
           drum banks.
  web      /tulipcc2, mounted on IDBFS (IndexedDB) by drivers/fs_web.c, so
           files survive a reload. The store is read in once at mount and
           written back by sync(), which tulip.py calls on a frame divider
           — emscripten's autoPersist alone is not reliable enough, the
           same conclusion tulipcc came to.

setup() makes the directory, moves into it, and puts it (and its lib/) on
sys.path, so a .py the user drops there is importable and shows up in the
boot banner's module list.
"""
import os
import sys

DIR_NAME = "tulipcc2"


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def mkdir(path):
    """mkdir -p for one component; already-there is success, not an error."""
    if not exists(path):
        os.mkdir(path)


def root():
    """This target's user directory, with a trailing slash."""
    if sys.platform in ("linux", "darwin"):
        home = os.getenv("HOME") or "."
        base = home + "/.local/share"
        if not exists(base):
            base = home + "/Documents"
        return base + "/" + DIR_NAME + "/"
    if sys.platform == "webassembly":
        return "/" + DIR_NAME + "/"
    return "/"                      # device: the vfs partition, already mounted


def mount():
    """Web only: attach IndexedDB under root(). Returns at once — the
    initial load is async; ready() says when it has landed."""
    import c_fs
    c_fs.mount(root().rstrip("/"))


def ready():
    """Web only: has the IndexedDB load finished? True everywhere else."""
    try:
        import c_fs
        return c_fs.ready()
    except ImportError:
        return True


def sync():
    """Web only: flush the filesystem back to IndexedDB. A no-op
    elsewhere, where writes already hit a real disk."""
    try:
        import c_fs
        c_fs.sync()
    except ImportError:
        pass


def setup():
    """Create the user directory, chdir into it, path-ify it. Returns it."""
    r = root()
    # no makedirs in MicroPython: walk the components, making what's missing
    grown = ""
    for part in r.split("/"):
        if not part:
            continue
        grown = grown + "/" + part
        mkdir(grown)
    mkdir(r + "lib")
    os.chdir(r)
    for p in (r + "lib", r.rstrip("/") or "/"):
        if p not in sys.path:
            sys.path.append(p)
    return r
