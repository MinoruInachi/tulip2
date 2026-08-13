"""appdata — where an app keeps what it wants to find again.

    class Midicontrol(ui.App):
        def closing(self):
            self.ui.save_data({"cc": [1, 2, 3]})

        def build(self):
            d = self.ui.load_data({})    # ...next boot

One file per app, in `data/` under the user's own directory, named after
the app: `data/midicontrol.py`. `appdata.save(name, obj)` and
`appdata.load(name, default)` are the same thing without a screen, for a
library or a test.

WHY A FOLDER AND NOT ONE BIG FILE: an app's data is the app's, and a
machine that runs several at once should not have them sharing a file
they can corrupt for each other. It also means `rm data/midicontrol.py`
is how you reset an app, which is a thing you can explain.

WHY NOT prefs.py: that is the MACHINE's settings — fonts, volume, wifi —
read at boot before there is a console, by code that can import nothing.
This is read when an app opens, by the app. Different lifetime, different
audience, different file.

THE FORMAT IS A PYTHON LITERAL, `repr` out and `exec` back, which is the
choice prefs.py and the tracker's song files both make and for the same
reason: this machine has an editor, so `edit("data/midicontrol.py")`
beats a format that needs a parser. It costs one real limitation and it
is worth knowing about — **only what `repr` round-trips can be saved**:
dicts, lists, tuples, strings, numbers, bools, None. An object of your
own comes back as `<Foo object at 0x...>`, which is a SyntaxError on the
way in, so save() checks before it writes rather than leaving you a file
that only fails next boot.

The file binds one name, `DATA`, and is `exec`'d — prefs.py's shape, and
not the `eval` of a bare literal that looks tidier. `eval` takes an
EXPRESSION, and a comment line above it is not part of one: the header
that tells you what the file is and that you may delete it is itself a
SyntaxError. A name to bind costs six characters and makes the file
something you can read, annotate and hand-edit, which is the entire
argument for keeping it in Python.

A broken one is reported and skipped, exactly like a broken settings
file: an app should come up with its defaults, not fail to open.
"""
import os

import fs

DIR = "data"


def dir():
    """The folder, ANCHORED at the user root with a trailing slash.

    It was relative ("data/"), on the argument that fs.setup() chdir'd
    into the user directory at boot — true, and wrong the moment
    anything moves the cwd: `cd("/sd/breaks")` at the prompt and the
    next app that saved its settings quietly built a data/ folder on
    the card. This machine has ONE working directory and pysh moves it;
    a drawer with a fixed home must spell that home out."""
    return fs.root() + DIR + "/"


def path(app):
    return dir() + str(app) + ".py"


def _ensure():
    fs.mkdir(fs.root() + DIR)


def saveable(obj):
    """Does this survive the round trip? A cheap, honest check: repr it
    and eval it back. Cheap because app data is small — it is a handful
    of settings, not a document — and honest because it tests the exact
    thing save() is about to do rather than a guess at which types are
    allowed."""
    try:
        return eval(repr(obj)) == obj
    except Exception:
        return False


def save(app, obj):
    """Write this app's data. Returns True if it landed.

    fs.sync() on the way out because the web target's filesystem is
    IndexedDB and a write is not durable until it is flushed — tulip.py
    syncs on a frame divider, but an app that just saved deserves to
    survive a tab closed one frame later."""
    if not saveable(obj):
        print("appdata: %s is not saveable (repr must round-trip)" % (app,))
        return False
    _ensure()
    try:
        f = open(path(app), "w")
    except OSError as e:
        print("appdata: cannot write %s (%s)" % (path(app), e))
        return False
    try:
        f.write("# %s - saved by the app. Plain Python: one name, one\n"
                "# value. Edit it or delete it; a broken one is ignored\n"
                "# and the app comes up with its defaults.\n" % (app,))
        f.write("DATA = ")
        f.write(repr(obj))
        f.write("\n")
    finally:
        f.close()
    fs.sync()
    return True


def load(app, default=None):
    """Read this app's data back, or `default` if there is none or it is
    broken. Never raises: an app that cannot read its settings should
    open anyway."""
    try:
        f = open(path(app))
    except OSError:
        return default
    try:
        src = f.read()
    except OSError:
        return default
    finally:
        f.close()
    ns = {}
    try:
        exec(src, ns)
    except Exception as e:
        print("appdata: %s is broken (%s); using defaults" % (path(app), e))
        return default
    if "DATA" not in ns:
        print("appdata: %s binds no DATA; using defaults" % (path(app),))
        return default
    return ns["DATA"]


def forget(app):
    """Delete this app's data. True if there was any."""
    try:
        os.remove(path(app))
    except OSError:
        return False
    fs.sync()
    return True


def apps():
    """Every app with something saved, alphabetically."""
    try:
        names = os.listdir(dir())
    except OSError:
        return []
    return sorted(n[:-3] for n in names if n.endswith(".py"))
