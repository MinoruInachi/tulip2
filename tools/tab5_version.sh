#!/usr/bin/env bash
# The Tab5's version, YYYYMMDD-N: the UTC day and which ROLLING RELEASE
# of that day this is, the first of a day being -0 (9:00 in Japan is
# when the day turns over). Prints it, or nothing when it cannot be
# worked out -- no gh, no network -- and the build then falls back to
# the commit-derived version in tools/gen_build_info.py.
#
# The number counts RELEASES, not commits. The commit-derived one
# counts the day's commits, and a rebase re-dates the whole branch to
# today, so it jumped to -12 the first time it was used.
#
# One rule for both callers: tools/tab5_release.sh names the release
# with it, and `make tab5`/`tab5-flash` stamp a local build with it, so
# a build of the released commit carries the release's own name, and a
# build of a newer commit the name the next release of it will get.
#
#   REPO=owner/name tools/tab5_version.sh     another repository
set -uo pipefail
cd "$(dirname "$0")/.."

REPO=${REPO:-MinoruInachi/tulip2}
TAG=tab5-rolling

SHA=$(git rev-parse HEAD 2>/dev/null) || exit 0
command -v gh >/dev/null 2>&1 || exit 0
PREV=$(gh release view "$TAG" -R "$REPO" --json name,targetCommitish \
       --jq '.name + " " + .targetCommitish' 2>/dev/null) || exit 0
# ...and a failed ask says NOTHING rather than -0: offline is not
# "no release today", and a -0 invented here would name a build after
# a release that already exists.

TODAY=$(date -u +%Y%m%d)
N=0
PREV_SHA=${PREV##* }
PREV_V=${PREV% *}
PREV_V=${PREV_V##* }
if [[ $PREV_V =~ ^([0-9]{8})-([0-9]+)$ ]] && [ "${BASH_REMATCH[1]}" = "$TODAY" ]; then
    if [ "$PREV_SHA" = "$SHA" ]; then
        N=${BASH_REMATCH[2]}               # republishing it: same name
    else
        N=$((BASH_REMATCH[2] + 1))
    fi
fi
echo "$TODAY-$N"
