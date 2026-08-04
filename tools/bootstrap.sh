#!/bin/sh
# Check out exactly the submodules tulip5 builds with, and not the
# twenty-four it does not.
#
# `git clone --recursive` is the obvious command and it is 767 MB wrong.
# amy and surfer have no submodules of their own, so all of that
# recursion is micropython's: it carries 26, one per family of board it
# supports, and the big ones are renesas/fsp (218 MB), btstack (107),
# tinyusb (52) and the alif security toolkit (51). tulip5 builds three
# ports and between them they want THREE entries off that list:
#
#   lib/micropython-lib   frozen manifests resolve require() out of it.
#                         ports/unix/variants/manifest.py asks for
#                         mip-cmdline and ssl, and the esp32 port's
#                         boards/manifest.py asks for bundle-networking,
#                         dht, upysh and friends -- both of which our own
#                         manifests include -- so `make mac` and
#                         `make esp32-p4x` fail without it. (`make web`
#                         does not need it: bindings/tulip5/web's
#                         manifest has no require() in it.)
#   lib/berkeley-db-1.xx  ports/unix names it unconditionally, for btree.
#   lib/mbedtls           the unix STANDARD variant enables SSL, and
#                         extmod/extmod.mk then compiles micropython's
#                         own mbedtls -- which is also why grepping the
#                         port Makefile for GIT_SUBMODULES misses it.
#                         Verified the honest way: a build without it
#                         dies in modtls_mbedtls.c.
#
# The list is checkable, not just readable: with micropython checked out,
#   make -C micropython/ports/unix submodules
# prints exactly these three (minus berkeley-db's peer libffi -- the near
# miss: the port wants it only under MICROPY_STANDALONE=1, and we take
# the system one through pkg-config). Nothing else in the 26 is reachable
# from a build here -- the esp32 port takes tinyusb and mbedtls from
# IDF's own components rather than micropython's copies, and every
# remaining entry belongs to a port we do not build.
#
# This is what `make submodules` runs, and re-running it is free.

set -eu

# However this was invoked, work from the repo root: the paths below are
# relative to it and someone will run it from tools/ eventually.
cd "$(dirname "$0")/.."

# The whole policy, in one place. A port that grows a new dependency is
# one line here plus a line in the comment above saying which build
# breaks without it.
TOP_SUBMODULES="amy surfer micropython"
MPY_SUBMODULES="lib/berkeley-db-1.xx lib/mbedtls lib/micropython-lib"

# Blobless partial clones: all the metadata (tags, branches, the full
# commit graph) and none of the history's file CONTENTS, with git
# fetching a blob only if something asks for one. That is most of the
# download here -- amy is 180 MB of repository for 3.7 MB of drum samples
# that have been rebaked more than once, and a blobless clone pays for
# the copy we check out rather than every copy there has ever been.
#
# --filter wants git 2.36; an older one refuses the option immediately,
# before fetching anything, so trying it costs nothing and the fallback
# is the plain form. This is micropython's own arrangement in
# py/mkrules.mk, kept deliberately in step.
#
# NOT --depth 1. A submodule is pinned to an exact commit and a shallow
# fetch only reaches the tip of a branch, so it works right up until the
# pin is one commit behind -- which is the normal state of a pin.
update() {
	dir=$1
	shift
	git -C "$dir" submodule sync -- "$@" >/dev/null
	git -C "$dir" submodule update --init --filter=blob:none -- "$@" && return 0
	echo "  (this git has no partial clone -- fetching the full history)"
	git -C "$dir" submodule update --init -- "$@"
}

echo "==> $TOP_SUBMODULES"
# Deliberately not --recursive: micropython's own submodules are the
# whole point of this script and are handled below, by name.
# shellcheck disable=SC2086
update . $TOP_SUBMODULES

echo "==> micropython: $MPY_SUBMODULES"
# shellcheck disable=SC2086
update micropython $MPY_SUBMODULES

# Say what landed rather than trusting an exit code. A checkout that only
# half happened leaves a directory that EXISTS and is empty, which every
# build then fails on much later and much less clearly -- micropython's
# own cmake carries a special-cased "micropython-lib not initialized"
# error for exactly this. Each marker is a file the build genuinely
# reads.
missing=
for f in \
	amy/src/patches.h \
	surfer/Makefile \
	micropython/py/mkrules.mk \
	micropython/lib/berkeley-db-1.xx/README \
	micropython/lib/mbedtls/include/mbedtls/platform.h \
	micropython/lib/micropython-lib/README.md
do
	[ -e "$f" ] || { echo "MISSING: $f"; missing=1; }
done

if [ -n "$missing" ]; then
	echo
	echo "Bootstrap incomplete. Re-run it, or say why:"
	echo "  git submodule status"
	echo "  git -C micropython submodule status $MPY_SUBMODULES"
	exit 1
fi

echo
echo "Ready. $(du -sh amy surfer micropython 2>/dev/null | awk '{printf "%s %s  ", $1, $2}')"
echo "Next: make mac && make run"
