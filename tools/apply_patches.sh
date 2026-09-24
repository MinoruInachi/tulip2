#!/bin/sh
# Apply tulip5's patches to a pinned submodule, idempotently, at build time.
#
#     tools/apply_patches.sh micropython patches/micropython
#
# The submodules are pinned and nothing is ever COMMITTED inside them, so
# a fix tulip5 needs before upstream has it lives here as a diff and is
# put into the submodule's working tree by every build that compiles it.
# Each patch is one of three things, and the script says which:
#
#   already applied  -> nothing to do (reverse-applies cleanly)
#   applies          -> applied now
#   neither          -> FAIL, loudly: the pin moved under the patch, or
#                       upstream took the fix. Look, then refresh or
#                       delete the patch -- never build without knowing
set -e
repo="$1"
dir="$2"
[ -d "$dir" ] || exit 0
for p in "$dir"/*.patch; do
    [ -e "$p" ] || continue
    abs="$(cd "$(dirname "$p")" && pwd)/$(basename "$p")"
    if git -C "$repo" apply --reverse --check "$abs" 2>/dev/null; then
        :
    elif git -C "$repo" apply --check "$abs" 2>/dev/null; then
        git -C "$repo" apply "$abs"
        echo "patched $repo: $(basename "$p")"
    else
        echo "ERROR: $p neither applies to $repo nor is already applied." >&2
        echo "       The pin moved, or upstream took the fix: refresh or remove it." >&2
        exit 1
    fi
done
