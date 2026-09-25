"""Tulip 2's filesystem: one user directory, on every target.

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

# Where the browser stages a dragged-in file before Tulip has looked at
# it. MEMFS, not the IDBFS mount, and see drivers/fs_web.c for why: a
# syncfs landing mid-drop must not be able to write a half-handled file
# into IndexedDB and leave it there for the next boot.
DROP_DIR = "/tmp/tulip2-drop"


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
        # TULIP_HOME RELOCATES THE WHOLE DRAWER, which is what a
        # HEADLESS TEST needs and could not have. appdata is anchored
        # HERE rather than at the cwd — deliberately, see appdata.dir()
        # — so a test that chdirs somewhere disposable and then boots an
        # app still reads, and WRITES, the user's real saved work.
        # test-gamma-export was loading somebody's actual gamma9001 song
        # instead of the starter beat it asserts against, failing five
        # checks for it, and autosaving over the song on the way out.
        # Unix only, like the HOME below it: every other target has one
        # drawer and no environment to read.
        alt = os.getenv("TULIP_HOME")
        if alt:
            return alt if alt.endswith("/") else alt + "/"
        home = os.getenv("HOME") or "."
        base = home + "/.local/share"
        if not exists(base):
            base = home + "/Documents"
        return base + "/" + DIR_NAME + "/"
    if sys.platform == "webassembly":
        return "/" + DIR_NAME + "/"
    if sys.platform == "win32":
        # Documents\tulipcc2, tulipcc's own Windows answer. Forward
        # slashes: Windows takes them, and every path this module builds
        # is joined with "/".
        alt = os.getenv("TULIP_HOME")
        if alt:
            alt = alt.replace("\\", "/")
            return alt if alt.endswith("/") else alt + "/"
        home = (os.getenv("USERPROFILE") or ".").replace("\\", "/")
        return home + "/Documents/" + DIR_NAME + "/"
    return "/"                      # device: the vfs partition, already mounted


def roots():
    """Every drawer user content can live in, each with a trailing
    slash: the user directory first, then a mounted SD card. THE one
    list for anything that scans for files by convention — an app's
    folder, recycle's breaks/, a ROM search. sys.path carries the same
    fact for IMPORTS (sd.mount appends /sd there); this is its data
    twin. Internal first, so a name that exists in both drawers means
    the internal one."""
    r = [root()]
    try:
        import sd
        p = sd.path()
        if p:
            r.append(p if p.endswith("/") else p + "/")
    except ImportError:
        pass
    return r


def mount():
    """Web only: attach IndexedDB under root(). Returns at once — the
    initial load is async; ready() says when it has landed."""
    import c_fs
    c_fs.mount(root().rstrip("/"))
    # ...and arm the page's drag-and-drop hook while we are here, since
    # it writes into the filesystem this call just made real.
    try:
        c_fs.drop_setup(DROP_DIR)
    except AttributeError:
        pass                        # an older driver: no drops, no error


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


def _isdir(path):
    try:
        return (os.stat(path)[0] & 0x4000) != 0     # S_IFDIR
    except OSError:
        return False


def _join(a, b):
    return a.rstrip("/") + "/" + b


def _copy(src, dst):
    """Copy in chunks and return the byte count. Chunks because a dropped
    file can be a megabyte of ROM and read() would hold two of it."""
    n = 0
    with open(src, "rb") as f:
        with open(dst, "wb") as g:
            while True:
                b = f.read(4096)
                if not b:
                    break
                g.write(b)
                n += len(b)
    return n


def _drain(stage, dest, rel, took):
    for name in os.listdir(stage):
        s = _join(stage, name)
        d = _join(dest, name)
        if _isdir(s):
            mkdir(d)
            _drain(s, d, rel + name + "/", took)
            try:
                os.rmdir(s)
            except OSError:
                pass
        else:
            # An existing file is REPLACED, and the report says so. The
            # alternative — landing beside it as name-1.py — leaves the
            # stale copy as the one `import name` still finds, which is
            # the opposite of what dropping an edited file means.
            note = "replaced" if exists(d) else ""
            try:
                took.append((rel + name, _copy(s, d), note))
            except OSError as e:      # out of space, a bad name, a
                took.append((rel + name, -1, str(e)))   # read-only dir
            try:
                os.remove(s)
            except OSError:
                pass


def take_drops(dest=None):
    """Web only: move everything the page staged from a drag-and-drop
    into `dest` (default: the working directory).

    Returns one `(name, size, note)` per file, where a size of -1 means
    the copy failed and `note` says why; otherwise `note` is "replaced"
    or "". Nested names are relative, so a dropped FOLDER arrives as a
    folder.

    Called by the page's drop handler through tulip.drops(), which is
    what puts the result on the console — the page hands over bytes and
    Tulip decides where they go. Nothing polls: a drop is an event, and
    calling into the VM from a DOM handler is what the MIDI menus
    already do."""
    if sys.platform != "webassembly" or not exists(DROP_DIR):
        return []                   # nothing stages here off the web
    took = []
    _drain(DROP_DIR, os.getcwd() if dest is None else dest, "", took)
    try:
        os.rmdir(DROP_DIR)
    except OSError:
        pass                        # something is left in it; next time
    if took:
        sync()                      # a drop deserves to survive the tab
    return took


def setup():
    """Create the user directory, chdir into it, path-ify it. Returns it."""
    r = root()
    # no makedirs in MicroPython: walk the components, making what's missing
    # A Windows root starts with a DRIVE ("C:/Users/..."), which takes no
    # leading slash and is never made; "/C:/..." is not a path there.
    grown = ""
    for part in r.split("/"):
        if not part:
            continue
        if not grown and part.endswith(":"):
            grown = part
            continue
        grown = grown + "/" + part
        mkdir(grown)
    mkdir(r + "lib")
    os.chdir(r)
    for p in (r + "lib", r.rstrip("/") or "/"):
        if p not in sys.path:
            sys.path.append(p)
    # ...and the card, if one answers — quietly, because an empty slot
    # is the commonest state there is. sd.boot() puts /sd on sys.path
    # AFTER the entries above, so the card can never shadow the drawer.
    try:
        import sd
        sd.boot()
    except Exception:           # noqa: BLE001 -- a card is optional
        pass
    return r
