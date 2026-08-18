"""Stamp this build: when it was made, and what it was made from.

build/gen/build_info.py, which the shared manifest freezes for device and
web and the desktop reads off sys.path like every other generated module
-- so one line in the boot banner says the same thing on all three, which
is the whole point. On the deployed web build especially there is
otherwise NO way to tell which version you are looking at.

Three fields rather than one, because they answer different questions
and the wrong one is misleading on its own:

  VERSION the release name: YYYYMMDD-N, the UTC day of the commit and
          which first-parent commit of that day it is (0-based). A sha
          is unreadable and unorderable; this is both -- "is my firmware
          older than the one that made this app" is integer arithmetic
          on the two halves, never a string compare (20260818-10 sorts
          before 20260818-2 as text). DERIVED FROM THE COMMIT, not from
          the build event, so rebuilding the same commit anywhere gives
          the same version -- which is what makes it a name OTA can
          publish. UTC because CI, the web deploy and a laptop in any
          timezone must agree on which day a commit belongs to. `+` when
          the tree was dirty, COMMIT's own rule: a version only you have
          must not claim a version everybody has.
  BUILD   when this binary was made. What a "did my flash take?" or "is
          the tab serving the new wasm?" question actually wants.
  COMMIT  what it was made FROM -- short sha, plus a `+` when the tree
          had uncommitted changes, which is the difference between a
          version somebody else can check out and one only you have.

Regenerated on every build (a FORCE prerequisite), which is the price of
an honest timestamp: the device and web builds re-freeze this one small
module and relink each time. If that ever costs more than it is worth,
the lever is to write only when COMMIT changes and let BUILD mean "when
this commit was first built here".

No git, or not a checkout at all (a source tarball): COMMIT is None and
the banner falls back to the timestamp alone rather than printing
something that looks like a sha and is not.
"""
import datetime
import subprocess
import sys
import time


def _version():
    """YYYYMMDD-N off HEAD, or None outside a checkout.

    The day is the COMMIT's day in UTC (%cI carries the offset, so the
    conversion needs no environment games), and N counts the other
    first-parent commits of that same UTC day underneath it --
    first-parent so a merge to main is one increment however many
    commits it brought. `rev-list --since` compares committer dates,
    which is the same clock %cI reports.
    """
    # A SHALLOW CLONE CANNOT COUNT THE DAY, so it gets no version
    # rather than a wrong one: the first CI run checked out at depth 1,
    # rev-list saw a single grafted commit, and the release published
    # itself as `-0`. None is loud downstream — the publish job refuses
    # a build_info with no VERSION — where a fabricated 0 looked
    # exactly like a real first-build-of-the-day.
    if _git("rev-parse", "--is-shallow-repository") == "true":
        return None
    iso = _git("show", "-s", "--format=%cI", "HEAD")
    if not iso:
        return None
    try:
        day = (datetime.datetime.fromisoformat(iso)
               .astimezone(datetime.timezone.utc).strftime("%Y%m%d"))
    except ValueError:
        return None
    count = _git("rev-list", "--count", "--first-parent", "HEAD",
                 "--since=%s-%s-%sT00:00:00+00:00"
                 % (day[:4], day[4:6], day[6:]))
    if not count or not count.isdigit() or int(count) < 1:
        return None
    return "%s-%d" % (day, int(count) - 1)


def _git(*args):
    try:
        out = subprocess.run(("git",) + args, capture_output=True,
                             timeout=5)
        if out.returncode != 0:
            return None
        return out.stdout.decode().strip()
    except (OSError, subprocess.SubprocessError):
        return None


def main(dst, target=""):
    commit = _git("rev-parse", "--short", "HEAD")
    version = _version()
    if commit is not None:
        # `status --porcelain`, NOT `diff --quiet`: the exit-code test
        # lied in CI (a fresh checkout's unrefreshed index reads as
        # changes) and its submodule semantics move between git
        # versions — the first release stamped itself `+` on a clean
        # checkout. status refreshes the index itself, and the two
        # flags pin what dirty MEANS: tracked changes and moved
        # submodule pins count, untracked litter inside a submodule
        # (a build dir, a copied partitions CSV) does not — that is
        # build machinery, not a version nobody else can check out.
        dirt = _git("status", "--porcelain", "--untracked-files=no",
                    "--ignore-submodules=dirty")
        if dirt is None or dirt != "":
            commit += "+"
            if version is not None:
                version += "+"
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")

    # LOCAL time, not UTC: this is read by a person looking at a machine
    # in front of them, and "did that flash take" is a question about the
    # clock on the wall. The device has no timezone of its own until
    # somebody sets one (clock.py), so baking the builder's local time in
    # is the only reading that needs no interpretation.
    stamp = time.strftime("%Y-%m-%d %H:%M")

    with open(dst, "w") as f:
        f.write("# generated by tools/gen_build_info.py -- do not edit\n"
                "# One line in the boot banner, the same on every target.\n"
                "VERSION = %r\n"
                "BUILD = %r\n"
                "COMMIT = %r\n"
                "BRANCH = %r\n"
                "TARGET = %r\n" % (version, stamp, commit, branch, target))

    sys.stderr.write("build_info: %s %s %s%s\n"
                     % (version or "(no version)", stamp,
                        commit or "(no git)",
                        " " + target if target else ""))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
