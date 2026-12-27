#!/usr/bin/env bash
# The Tab5's ROLLING RELEASE: one GitHub release under the fixed tag
# `tab5-rolling`, rebuilt from HEAD and REPLACED each time, so its
# download links never change and always name the newest build.
#
#   tools/tab5_release.sh                 build and publish
#   REPO=owner/name tools/tab5_release.sh another repository
#
# It refuses a dirty tree and an unpushed HEAD: the build stamps its
# version from the commit (a dirty tree gets a `+`), and a release whose
# tag names a commit nobody can fetch is a release nobody can rebuild.
#
# The repository is named, never inferred: this is a fork, and `gh`
# left to itself picks the upstream.
set -euo pipefail
cd "$(dirname "$0")/.."

REPO=${REPO:-MinoruInachi/tulip2}
TAG=tab5-rolling
IDF_V1X=${IDF_V1X:-$HOME/.espressif/v5.5.5/esp-idf/export.sh}

if [ -n "$(git status --porcelain --untracked-files=no -- . ':!amy' ':!micropython' ':!surfer')" ]; then
    echo "tab5_release: the tree has uncommitted changes; commit first" >&2
    exit 1
fi
SHA=$(git rev-parse HEAD)
BRANCH=$(git rev-parse --abbrev-ref HEAD)
git fetch -q origin "$BRANCH"
if ! git merge-base --is-ancestor "$SHA" "origin/$BRANCH"; then
    echo "tab5_release: HEAD is not on origin/$BRANCH; push first" >&2
    exit 1
fi

# THE NUMBER COUNTS RELEASES, NOT COMMITS, and starts again at 0 each
# UTC day: tools/tab5_version.sh has the rule, shared with `make tab5`
# so a local build carries the same name. A release that cannot name
# itself does not go out with the commit-derived number instead.
TULIP_VERSION=$(REPO="$REPO" tools/tab5_version.sh)
[ -n "$TULIP_VERSION" ] || {
    echo "tab5_release: could not work out the version (gh?)" >&2; exit 1; }
export TULIP_VERSION

make tab5-image IDF_V1X="$IDF_V1X"
VERSION=$(sed -n "s/^VERSION = [\"']\(.*\)[\"']$/\1/p" build/gen/build_info.py)
[ "$VERSION" = "$TULIP_VERSION" ] || {
    echo "tab5_release: build_info says '$VERSION', wanted $TULIP_VERSION" >&2
    exit 1; }
cp amy/build/drums.bin build/drums.bin

NOTES=$(mktemp)
trap 'rm -f "$NOTES"' EXIT
cat > "$NOTES" <<EOF
Tulip 2 for the **M5Stack Tab5** -- a rolling release, rebuilt from
\`$BRANCH\` and replaced each time. This build: **$VERSION**
(\`${SHA:0:7}\`).

| file | write at | what |
|---|---|---|
| \`tulip2-tab5.bin\` | \`0x0\` | everything: bootloader, partitions, app, drum banks. **Erases your files** on the Tab5 -- for a new or wiped machine |
| \`tulip2-tab5-app.bin\` | \`0x10000\` | the app alone, to update a Tab5 already running Tulip 2. Your files stay |
| \`drums.bin\` | \`0xC10000\` | the drum banks (already inside \`tulip2-tab5.bin\`) |

Connect the Tab5's USB-C port to the computer, then with esptool:

\`\`\`
esptool.py --chip esp32p4 -p PORT -b 921600 write_flash 0x0 tulip2-tab5.bin
esptool.py --chip esp32p4 -p PORT -b 921600 write_flash 0x10000 tulip2-tab5-app.bin
\`\`\`

Runs on the v1 (ILI9881C) and v2 (ST7121) Tab5 panels. Not an official
Tulip 2 release.
EOF

# delete-and-recreate rather than edit: the tag has to MOVE to this
# commit, and a release cannot outlive its tag
if gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
    gh release delete "$TAG" -R "$REPO" --cleanup-tag --yes
fi
git push -q origin ":refs/tags/$TAG" 2>/dev/null || true
gh release create "$TAG" -R "$REPO" --target "$SHA" --prerelease \
    --title "Tulip 2 for M5Stack Tab5 (rolling) $VERSION" \
    --notes-file "$NOTES" \
    build/tulip2-tab5.bin build/tulip2-tab5-app.bin build/drums.bin
echo "→ https://github.com/$REPO/releases/tag/$TAG"
