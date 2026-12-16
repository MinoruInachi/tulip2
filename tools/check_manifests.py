"""An app that is FROZEN but not LISTED is invisible — `make lint`.

Three lists have to agree about what an app is, and nothing made them:

  apps/<name>.py                 the file
  boards/*/manifest.py           what the device build freezes
  bindings/tulip2/web/manifest.py    ...and the browser build
  ui.FROZEN_APPS                 what the LAUNCHER will show

The launcher decides by reading a module's source for `(ui.App)` —
`is_app()` — because importing to find out would RUN it. A frozen module
has no source to read, so `FROZEN_APPS` is the escape hatch, and a name
that is frozen but missing from it simply does not exist as far as the
Apps list is concerned.

That is not a hypothetical: atlas and pixie were written, tested and
shipped while being in NEITHER manifest, so they worked on the desktop
(where apps/ is a real directory on sys.path) and were absent from the
web build with no error anywhere. The desktop is the one target that
cannot see this class of bug, and it is the target everything is tested
on — so it needs a check that does not run anything.

The reverse direction matters too but is not an error: a name in
FROZEN_APPS that no manifest freezes is dead weight rather than a broken
build, so it is reported and does not fail.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

MANIFESTS = ["bindings/tulip2/web/manifest.py",
             "bindings/tulip_manifest.py"]
for board in sorted(os.listdir(os.path.join(REPO, "boards"))):
    p = "boards/%s/manifest.py" % board
    if os.path.isfile(os.path.join(REPO, p)):
        MANIFESTS.append(p)

# module("foo.py", base_path=...) where the base path is the apps dir —
# either written out (the board manifests, at whatever relative depth) or
# the shared file's `APPS` constant. The apps DIRECTORY is what makes a
# frozen module an app rather than a library, so that is what to match on
# rather than a list of names this would then have to be kept in step
# with — which is the whole failure being fixed.
_APP_MOD = re.compile(r'module\(\s*"([a-z0-9_]+)\.py"\s*,\s*'
                      r'base_path=(?:"[^"]*apps"|APPS)\s*\)')


def frozen_apps():
    """{name: [manifests that freeze it]} for everything out of apps/."""
    out = {}
    for m in MANIFESTS:
        try:
            with open(os.path.join(REPO, m), encoding="utf-8") as f:
                src = f.read()
        except OSError:
            continue
        for name in _APP_MOD.findall(src):
            out.setdefault(name, []).append(m)
    return out


def tuple_named(name):
    """One of ui.py's name tuples, read as TEXT. Importing ui.py would
    pull in surfer, a C module this check has no business needing —
    `make lint` runs with no build at all."""
    with open(os.path.join(REPO, "python", "ui.py"), encoding="utf-8") as f:
        src = f.read()
    m = re.search(name + r"\s*=\s*\((.*?)\)", src, re.S)
    if not m:
        return None
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def listed():
    return tuple_named("FROZEN_APPS")


# every .py the shared manifest freezes, and the device's own extras
_ANY_MOD = re.compile(r'module\(\s*"([a-z0-9_]+)\.py"')


def frozen_modules():
    """{"shared": names both targets freeze, "device": the extras}."""
    def names_in(path):
        try:
            with open(os.path.join(REPO, path), encoding="utf-8") as f:
                return set(_ANY_MOD.findall(f.read()))
        except OSError:
            return set()
    shared = names_in("bindings/tulip_manifest.py")
    # the amy PACKAGE is frozen by the shared manifest and is importable
    # by name, but it is a package() rather than a module()
    if 'package("amy"' in open(
            os.path.join(REPO, "bindings/tulip_manifest.py"),
            encoding="utf-8").read():
        shared.add("amy")
    device = set()
    for board in sorted(os.listdir(os.path.join(REPO, "boards"))):
        device |= names_in("boards/%s/manifest.py" % board)
    return {"shared": shared, "device": device - shared}


_ART_IMPORT = re.compile(
    r"^\s*(?:import|from)\s+(\w+_(?:assets|models|sounds|patches|icons))\b",
    re.M)


def is_app_source(name):
    """The same question is_app() asks, on the file: does it follow the
    protocol? A frozen module that is NOT an app (editor.py is two lines
    and builds no screen) still belongs in FROZEN_APPS, so this only
    reports — it never decides."""
    p = os.path.join(REPO, "apps", name + ".py")
    try:
        with open(p, encoding="utf-8") as f:
            return "(ui.App)" in f.read() or "ui.UIScreen(" in f.read()
    except OSError:
        return False


def main():
    froz = frozen_apps()
    names = listed()
    if names is None:
        print("check_manifests: could not find FROZEN_APPS in python/ui.py")
        return 1

    problems = []
    for name in sorted(froz):
        if not os.path.isfile(os.path.join(REPO, "apps", name + ".py")):
            problems.append("%s is frozen by %s but apps/%s.py does not exist"
                            % (name, ", ".join(froz[name]), name))
        elif name not in names and is_app_source(name):
            # Only an APP has to be listed. bench and amybench are frozen
            # and are correctly absent: they print rather than present,
            # so is_app() would reject them on the desktop too and the
            # launcher is right not to offer them.
            problems.append(
                "%s is frozen by %s but is NOT in ui.FROZEN_APPS — it will "
                "not appear in the launcher on those targets"
                % (name, ", ".join(froz[name])))

    # ...and every app that exists should be frozen SOMEWHERE, or it is a
    # desktop-only app by accident rather than by decision.
    for f in sorted(os.listdir(os.path.join(REPO, "apps"))):
        if not f.endswith(".py"):
            continue
        name = f[:-3]
        if name in froz or not is_app_source(name):
            continue
        problems.append("apps/%s.py is an app but no manifest freezes it — "
                        "it exists on the desktop and nowhere else" % name)

    # ---- and the IMPORT lists, which is where this actually bit ----
    # modules() cannot enumerate frozen modules, so FROZEN_MODULES is the
    # boot banner's and the launcher's only source of truth on a frozen
    # target. A name in it that nothing freezes is an import that fails;
    # an APP that is frozen and not in it is invisible. Both happened.
    froz_any = frozen_modules()
    shared, device_only = froz_any["shared"], froz_any["device"]
    for tup, avail, what in ((tuple_named("FROZEN_MODULES"),
                              shared, "FROZEN_MODULES"),
                             (tuple_named("DEVICE_MODULES"),
                              shared | device_only, "DEVICE_MODULES")):
        if tup is None:
            problems.append("could not find %s in python/ui.py" % what)
            continue
        for n in sorted(tup):
            if n not in avail:
                problems.append(
                    "ui.%s lists %r, which no manifest freezes — importing "
                    "it on a frozen target fails" % (what, n))
    fm = tuple_named("FROZEN_MODULES") or set()
    dm = tuple_named("DEVICE_MODULES") or set()
    for name in sorted(froz):
        if is_app_source(name) and name not in fm and name not in dm:
            problems.append(
                "%s is a frozen app but is in neither ui.FROZEN_MODULES nor "
                "ui.DEVICE_MODULES — it cannot be imported by name on a "
                "frozen target" % name)

    # ---- and the ART an app imports ----
    # The desktop has surfer's examples and build/gen on sys.path, so an
    # unfrozen picture module is found there and missing everywhere else.
    # pulse shipped broken that way when space_assets left with `space`.
    for name in sorted(froz):
        p = os.path.join(REPO, "apps", name + ".py")
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            src = f.read()
        for dep in sorted(set(_ART_IMPORT.findall(src))):
            if dep not in shared and not (dep in device_only
                                          and name in device_only):
                problems.append("apps/%s.py imports %s, which no manifest "
                                "freezes" % (name, dep))

    stale = sorted(n for n in names if n not in froz)
    if stale:
        print("note: in FROZEN_APPS but frozen by no manifest: %s"
              % ", ".join(stale))

    if problems:
        print("check_manifests: %d problem(s)" % len(problems))
        for p in problems:
            print("  " + p)
        return 1
    print("manifests: %d frozen apps, all listed" % len(froz))
    return 0


if __name__ == "__main__":
    sys.exit(main())
